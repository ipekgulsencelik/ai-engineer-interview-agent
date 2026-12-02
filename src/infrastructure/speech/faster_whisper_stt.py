"""Local speech-to-text with faster-whisper (decision 17 primary).

The package and model are optional (requirements-voice.txt) and loaded on
first use only, so the text-only mode never pays for them (decision 16).
"""

from __future__ import annotations

import io
import threading
from typing import Any

from src.application.ports.speech import SpeechProviderError, TimedWord, Transcript

# Whisper tends to drop disfluencies; a prompt written with fillers makes it
# keep "um"/"uh", which the fluency analysis counts.
FILLER_PROMPT = "Umm, let me think, uh... like, hmm. Okay, so, you know, here's my answer."


class FasterWhisperSpeechToText:
    name = "faster_whisper"

    def __init__(self, *, model_size: str = "base", device: str = "cpu", compute_type: str = "int8") -> None:
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._model: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._model is None:
                try:
                    from faster_whisper import WhisperModel
                except ImportError as exc:
                    raise SpeechProviderError("faster-whisper is not installed (requirements-voice.txt).") from exc
                try:
                    self._model = WhisperModel(
                        self._model_size, device=self._device, compute_type=self._compute_type
                    )
                except Exception as exc:  # noqa: BLE001 - download/runtime errors vary
                    raise SpeechProviderError(f"Could not load Whisper model {self._model_size!r}.") from exc
            return self._model

    def transcribe(self, audio: bytes, *, filename: str, language: str | None) -> Transcript:
        model = self._load()
        try:
            segments, info = model.transcribe(
                io.BytesIO(audio),
                language=language,
                vad_filter=True,
                word_timestamps=True,
                initial_prompt=FILLER_PROMPT if language in (None, "en") else None,
            )
            segments = list(segments)  # the generator does the decoding
            text = " ".join(segment.text.strip() for segment in segments)
            words = tuple(
                TimedWord(word=w.word.strip(), start=float(w.start), end=float(w.end))
                for segment in segments
                for w in (getattr(segment, "words", None) or ())
                if w.word.strip()
            )
        except Exception as exc:  # noqa: BLE001 - decoder errors vary
            raise SpeechProviderError("Local transcription failed.") from exc
        return Transcript(
            text=text,
            provider=self.name,
            duration_seconds=getattr(info, "duration", None),
            language=getattr(info, "language", None),
            words=words,
        )
