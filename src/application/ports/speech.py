"""Speech ports for the voice interview mode (Faz 5, decisions 16 and 17)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class SpeechProviderError(RuntimeError):
    """One provider failed (missing package, model, key, network, bad audio)."""


class SpeechUnavailableError(RuntimeError):
    """Every configured provider failed or none is configured."""


@dataclass(frozen=True, slots=True)
class TimedWord:
    word: str
    start: float  # seconds from the start of the audio
    end: float


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str
    provider: str
    # Seconds of audio, when the provider reports it.
    duration_seconds: float | None = None
    language: str | None = None
    # Word timings, when the provider reports them (fluency analysis).
    words: tuple[TimedWord, ...] = ()


@dataclass(frozen=True, slots=True)
class SpeechAudio:
    content: bytes
    media_type: str  # e.g. "audio/mpeg", "audio/wav"
    provider: str


class SpeechToText(Protocol):
    name: str

    def transcribe(self, audio: bytes, *, filename: str, language: str | None) -> Transcript: ...


class TextToSpeech(Protocol):
    name: str
    # Identifies the voice output (provider, voice, model) for caching.
    cache_key: str

    def synthesize(self, text: str) -> SpeechAudio: ...
