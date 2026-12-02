"""Test doubles and audio samples for the voice interview tests."""

from __future__ import annotations

import io
import wave

from src.application.ports.speech import SpeechAudio, SpeechProviderError, Transcript


def wav_bytes(seconds: float = 0.2, rate: int = 16000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * int(seconds * rate))
    return buffer.getvalue()


class FakeSTT:
    def __init__(self, name: str = "fake_stt", text: str = "retrieval grounds the answer", fail: bool = False):
        self.name = name
        self.text = text
        self.fail = fail
        self.calls: list[tuple[int, str, str | None]] = []

    def transcribe(self, audio: bytes, *, filename: str, language: str | None) -> Transcript:
        self.calls.append((len(audio), filename, language))
        if self.fail:
            raise SpeechProviderError(f"{self.name} down")
        return Transcript(text=self.text, provider=self.name, duration_seconds=0.2, language=language)


class FakeTTS:
    def __init__(self, name: str = "fake_tts", fail: bool = False, media_type: str = "audio/mpeg"):
        self.name = name
        self.cache_key = f"{name}:voice"
        self.fail = fail
        self.media_type = media_type
        self.calls: list[str] = []

    def synthesize(self, text: str) -> SpeechAudio:
        self.calls.append(text)
        if self.fail:
            raise SpeechProviderError(f"{self.name} down")
        return SpeechAudio(content=b"ID3" + text.encode()[:20], media_type=self.media_type, provider=self.name)
