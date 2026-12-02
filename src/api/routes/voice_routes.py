"""Voice interview API (Faz 5, decisions 16 and 17).

- POST /voice/transcriptions: recorded answer -> transcript. The candidate
  reviews the transcript and submits it through the ordinary
  POST /interview/sessions/{id}/answers, so grading, ownership and the
  interview graph have a single text path. The audio is not stored.
- GET /voice/questions/{question_id}/speech: a bank question read aloud.
  Only bank questions are synthesized (no arbitrary text), and results are
  cached on disk, so the TTS quota is spent once per question and voice.

Both are candidate-data routes: authenticated before the body is read,
bounded and admission-controlled by the ASGI gates, and denied in
production by the exposure allowlist. With VOICE_ENABLED=false they answer
404 and no speech package is loaded.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from src.api.dependencies.interview_dependencies import ServiceContainerDependency
from src.api.security.candidate_identity import get_candidate_identity
from src.application.ports.speech import SpeechUnavailableError
from src.application.services.fluency import analyze_fluency
from src.application.services.voice_service import (
    MAX_AUDIO_BYTES,
    InvalidAudioError,
)

router = APIRouter(
    prefix="/voice",
    tags=["Voice"],
    dependencies=[Depends(get_candidate_identity)],
)

_LANGUAGES = {"en", "tr"}


class FillerCount(BaseModel):
    word: str
    count: int


class FluencyView(BaseModel):
    """Delivery feedback; it never changes the answer's technical score."""

    words: int
    speaking_seconds: float | None
    words_per_minute: float | None
    pauses: int
    long_pauses: int
    longest_pause_seconds: float | None
    fillers: int
    fillers_per_100_words: float | None
    top_fillers: list[FillerCount]
    # False when the provider gave no word timings (pauses unknown, rate approximate).
    timed: bool
    tips: list[str]


class TranscriptionResponse(BaseModel):
    text: str
    provider: str
    duration_seconds: float | None = None
    language: str | None = None
    fluency: FluencyView


class VoiceStatusResponse(BaseModel):
    enabled: bool
    speech_to_text: bool
    text_to_speech: bool


def _require_voice(container: ServiceContainerDependency) -> None:
    if not container.voice_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voice mode is not enabled.")


VoiceEnabled = Annotated[None, Depends(_require_voice)]


@router.get("/status", response_model=VoiceStatusResponse)
def voice_status(container: ServiceContainerDependency) -> VoiceStatusResponse:
    """Whether the UI should offer the voice toggle, and which halves work."""
    if not container.voice_enabled:
        return VoiceStatusResponse(enabled=False, speech_to_text=False, text_to_speech=False)
    return VoiceStatusResponse(
        enabled=True,
        speech_to_text=container.speech_to_text.available,
        text_to_speech=container.question_speech.available,
    )


async def _read_limited(file: UploadFile, limit: int) -> bytes:
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"Audio exceeds {limit // (1024 * 1024)} MiB.",
        )
    return content


@router.post("/transcriptions", response_model=TranscriptionResponse)
async def transcribe(
    _: VoiceEnabled,
    container: ServiceContainerDependency,
    audio: UploadFile = File(...),
    language: str | None = Form(default=None),
) -> TranscriptionResponse:
    """Transcribe one recorded answer; the audio is discarded afterwards."""
    if language is not None and language not in _LANGUAGES:
        raise HTTPException(422, f"language must be one of {sorted(_LANGUAGES)}.")
    try:
        content = await _read_limited(audio, MAX_AUDIO_BYTES)
    finally:
        await audio.close()
    try:
        # Local Whisper and the Groq call block; keep the event loop free.
        transcript = await run_in_threadpool(
            container.speech_to_text.transcribe, content, language=language
        )
    except InvalidAudioError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    except SpeechUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    if not transcript.text:
        raise HTTPException(422, "No speech was recognized; try again or type your answer.")
    fluency = analyze_fluency(transcript)
    return TranscriptionResponse(
        text=transcript.text,
        provider=transcript.provider,
        duration_seconds=transcript.duration_seconds,
        language=transcript.language,
        fluency=FluencyView(
            words=fluency.words,
            speaking_seconds=fluency.speaking_seconds,
            words_per_minute=fluency.words_per_minute,
            pauses=fluency.pauses,
            long_pauses=fluency.long_pauses,
            longest_pause_seconds=fluency.longest_pause_seconds,
            fillers=fluency.fillers,
            fillers_per_100_words=fluency.fillers_per_100_words,
            top_fillers=[FillerCount(word=w, count=c) for w, c in fluency.top_fillers],
            timed=fluency.timed,
            tips=list(fluency.tips),
        ),
    )


@router.get(
    "/questions/{question_id}/speech",
    response_class=Response,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}}},
)
async def question_speech(
    question_id: str,
    _: VoiceEnabled,
    container: ServiceContainerDependency,
) -> Response:
    """A bank question read aloud by the configured interviewer voice."""
    try:
        audio = await run_in_threadpool(container.question_speech.question_audio, question_id)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown question.") from exc
    except SpeechUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return Response(
        content=audio.content,
        media_type=audio.media_type,
        # Bank question audio is not candidate data, but the route is
        # authenticated; let only the requesting browser cache it.
        headers={"Cache-Control": "private, max-age=86400", "X-Speech-Provider": audio.provider},
    )
