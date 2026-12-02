"""Speech-to-text through Groq's hosted Whisper (decision 17 fallback)."""

from __future__ import annotations

from typing import Any

from src.application.ports.speech import SpeechProviderError, Transcript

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
                temperature=0.0,
            )
        except Exception as exc:  # noqa: BLE001 - network/API errors vary
            raise SpeechProviderError(f"Groq transcription failed ({type(exc).__name__}).") from exc
        return Transcript(
            text=str(getattr(result, "text", "") or ""),
            provider=self.name,
            duration_seconds=getattr(result, "duration", None),
            language=getattr(result, "language", None),
        )
