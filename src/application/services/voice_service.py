"""Voice interview services (Faz 5).

- Speech-to-text with a provider fallback chain (decision 17: local
  faster-whisper first, Groq Whisper as fallback).
- Text-to-speech of bank questions with the same fallback pattern
  (ElevenLabs first, offline piper as fallback) and an on-disk cache: bank
  questions are fixed, so each is synthesized once per voice.

Audio is never stored: uploads are transcribed in memory and discarded.
Only the transcript goes on, through the ordinary text answer path.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from src.application.ports.question_repository import QuestionRepository
from src.application.ports.speech import (
    SpeechAudio,
    SpeechProviderError,
    SpeechToText,
    SpeechUnavailableError,
    TextToSpeech,
    Transcript,
)
from src.shared.logging.logger import logger

# Upload limit for one recorded answer. 16 kHz mono 16-bit WAV (what the
# browser recorder produces) is ~32 KB/s, so this is ~5 minutes of speech.
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_TRANSCRIPT_CHARS = 8000  # same as a typed answer (MAX_ANSWER_CHARS)

class InvalidAudioError(ValueError):
    """Not a supported audio container, empty, or too large."""


def detect_audio_format(audio: bytes) -> str:
    """Identify the container from its magic bytes, not from client claims."""
    if len(audio) < 12:
        raise InvalidAudioError("Audio is empty or truncated.")
    if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        return "wav"
    if audio[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if audio[:4] == b"OggS":
        return "ogg"
    if audio[:3] == b"ID3" or (audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0):
        return "mp3"
    if audio[4:8] == b"ftyp":
        return "m4a"
    raise InvalidAudioError("Unsupported audio format; use WAV, WebM, Ogg, MP3 or M4A.")


def validate_audio(audio: bytes, *, max_bytes: int = MAX_AUDIO_BYTES) -> str:
    if len(audio) > max_bytes:
        raise InvalidAudioError(f"Audio exceeds {max_bytes // (1024 * 1024)} MiB.")
    return detect_audio_format(audio)


@dataclass
class SpeechToTextService:
    providers: Sequence[SpeechToText]

    @property
    def available(self) -> bool:
        return bool(self.providers)

    def transcribe(self, audio: bytes, *, language: str | None = None) -> Transcript:
        audio_format = validate_audio(audio)
        if not self.providers:
            raise SpeechUnavailableError("No speech-to-text provider is configured.")
        for provider in self.providers:
            try:
                transcript = provider.transcribe(
                    audio, filename=f"answer.{audio_format}", language=language
                )
            except SpeechProviderError as exc:
                # Next provider; the reason is logged without audio or text.
                logger.warning("Speech-to-text provider failed.", provider=provider.name, error=str(exc))
                continue
            text = " ".join(transcript.text.split())[:MAX_TRANSCRIPT_CHARS]
            return Transcript(
                text=text,
                provider=transcript.provider,
                duration_seconds=transcript.duration_seconds,
                language=transcript.language,
                words=transcript.words,
            )
        raise SpeechUnavailableError("Speech-to-text is unavailable; please type your answer.")


@dataclass
class QuestionSpeechService:
    """Synthesizes bank questions only; arbitrary text is never accepted."""

    providers: Sequence[TextToSpeech]
    question_repository: QuestionRepository
    cache_directory: Path | None = None

    @property
    def available(self) -> bool:
        return bool(self.providers)

    def question_audio(self, question_id: str) -> SpeechAudio:
        try:
            question = self.question_repository.get_by_id(question_id)
        except ValueError as exc:  # malformed id (QuestionLookupError)
            raise KeyError(question_id) from exc
        if question is None:
            raise KeyError(question_id)
        if not self.providers:
            raise SpeechUnavailableError("No text-to-speech provider is configured.")
        for provider in self.providers:
            cached = self._read_cache(provider, question.text)
            if cached is not None:
                return cached
            try:
                audio = provider.synthesize(question.text)
            except SpeechProviderError as exc:
                logger.warning("Text-to-speech provider failed.", provider=provider.name, error=str(exc))
                continue
            self._write_cache(provider, question.text, audio)
            return audio
        raise SpeechUnavailableError("Text-to-speech is unavailable; read the question instead.")

    # Cache: <dir>/<sha256(cache_key|text)>.<ext>; the media type is implied
    # by the extension, the provider name by the cache key.

    def _path(self, provider: TextToSpeech, text: str, media_type: str) -> Path | None:
        if self.cache_directory is None:
            return None
        digest = hashlib.sha256(f"{provider.cache_key}\n{text}".encode()).hexdigest()
        extension = "mp3" if media_type == "audio/mpeg" else "wav"
        return self.cache_directory / f"{digest}.{extension}"

    def _read_cache(self, provider: TextToSpeech, text: str) -> SpeechAudio | None:
        for media_type in ("audio/mpeg", "audio/wav"):
            path = self._path(provider, text, media_type)
            if path is not None and path.is_file():
                return SpeechAudio(content=path.read_bytes(), media_type=media_type, provider=provider.name)
        return None

    def _write_cache(self, provider: TextToSpeech, text: str, audio: SpeechAudio) -> None:
        path = self._path(provider, text, audio.media_type)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Atomic: concurrent requests never read a half-written file.
            fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            with os.fdopen(fd, "wb") as handle:
                handle.write(audio.content)
            os.replace(tmp, path)
        except OSError as exc:
            logger.warning("Could not cache question audio.", error=str(exc))
