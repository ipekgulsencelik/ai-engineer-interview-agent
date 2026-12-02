"""Offline text-to-speech with piper (decision 17 fallback).

Optional package (requirements-voice.txt) and a voice model file
(PIPER_MODEL_PATH, e.g. en_US-lessac-medium.onnx); loaded on first use.
"""

from __future__ import annotations

import io
import threading
import wave
from pathlib import Path
from typing import Any

from src.application.ports.speech import SpeechAudio, SpeechProviderError


class PiperTextToSpeech:
    name = "piper"

    def __init__(self, *, model_path: Path | str) -> None:
        self._model_path = Path(model_path)
        self._voice: Any = None
        self._lock = threading.Lock()
        self.cache_key = f"{self.name}:{self._model_path.name}"

    def _load(self) -> Any:
        with self._lock:
            if self._voice is None:
                try:
                    from piper import PiperVoice
                except ImportError as exc:
                    raise SpeechProviderError("piper-tts is not installed (requirements-voice.txt).") from exc
                if not self._model_path.is_file():
                    raise SpeechProviderError(f"Piper voice model not found: {self._model_path.name}")
                try:
                    self._voice = PiperVoice.load(str(self._model_path))
                except Exception as exc:  # noqa: BLE001
                    raise SpeechProviderError("Could not load the piper voice.") from exc
            return self._voice

    def synthesize(self, text: str) -> SpeechAudio:
        voice = self._load()
        buffer = io.BytesIO()
        try:
            with wave.open(buffer, "wb") as wav:
                voice.synthesize_wav(text, wav)
        except Exception as exc:  # noqa: BLE001
            raise SpeechProviderError("Piper synthesis failed.") from exc
        return SpeechAudio(content=buffer.getvalue(), media_type="audio/wav", provider=self.name)
