"""Speech-to-text through Groq's hosted Whisper (decision 17 fallback)."""

from __future__ import annotations

from typing import Any

from src.application.ports.speech import SpeechProviderError, TimedWord, Transcript
from src.infrastructure.speech.faster_whisper_stt import FILLER_PROMPT

DEFAULT_MODEL = "whisper-large-v3-turbo"
TIMEOUT_SECONDS = 60.0


class GroqWhisperSpeechToText:
    name = "groq_whisper"

    def __init__(self, *, api_key: str, model: str = DEFAULT_MODEL, client: Any = None) -> None:
        if not api_key.strip() and client is None:
            raise ValueError("Groq Whisper needs GROQ_API_KEY.")
        self._api_key = api_key
        self._model = model
        self._client = client

    def _groq(self) -> Any:
        if self._client is None:
            from groq import Groq

            self._client = Groq(api_key=self._api_key, timeout=TIMEOUT_SECONDS, max_retries=1)
        return self._client

    def transcribe(self, audio: bytes, *, filename: str, language: str | None) -> Transcript:
        try:
            result = self._groq().audio.transcriptions.create(
                file=(filename, audio),
                model=self._model,
                language=language,
                response_format="verbose_json",
                timestamp_granularities=["word", "segment"],
                prompt=FILLER_PROMPT if language in (None, "en") else None,
                temperature=0.0,
            )
        except Exception as exc:  # noqa: BLE001 - network/API errors vary
            raise SpeechProviderError(f"Groq transcription failed ({type(exc).__name__}).") from exc
        data = _as_dict(result)
        return Transcript(
            text=str(data.get("text") or ""),
            provider=self.name,
            duration_seconds=_number(data.get("duration")),
            language=data.get("language"),
            words=_words(data.get("words")),
        )


def _as_dict(result: Any) -> dict[str, Any]:
    """The SDK model declares only `text`; verbose fields arrive as extras."""
    if hasattr(result, "to_dict"):
        return dict(result.to_dict())
    if isinstance(result, dict):
        return result
    return {k: getattr(result, k) for k in ("text", "duration", "language", "words") if hasattr(result, k)}


def _number(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _words(raw: Any) -> tuple[TimedWord, ...]:
    words = []
    for item in raw or ():
        get = item.get if isinstance(item, dict) else lambda k, i=item: getattr(i, k, None)
        word, start, end = str(get("word") or "").strip(), _number(get("start")), _number(get("end"))
        if word and start is not None and end is not None:
            words.append(TimedWord(word=word, start=start, end=end))
    return tuple(words)
