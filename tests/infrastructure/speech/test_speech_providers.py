"""Speech provider adapters and the configured provider chains."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from src.application.ports.speech import SpeechProviderError
from src.config.settings import Settings
from src.infrastructure.speech.elevenlabs_tts import ElevenLabsTextToSpeech
from src.infrastructure.speech.factory import (
    speech_to_text_providers,
    text_to_speech_providers,
)
from src.infrastructure.speech.faster_whisper_stt import FasterWhisperSpeechToText
from src.infrastructure.speech.groq_whisper_stt import GroqWhisperSpeechToText
from src.infrastructure.speech.piper_tts import PiperTextToSpeech
from tests.speech_fakes import wav_bytes


class FakeGroq:
    def __init__(self, result=None, error: Exception | None = None):
        self.kwargs: dict = {}

        def create(**kwargs):
            self.kwargs = kwargs
            if error is not None:
                raise error
            return result

        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=create))


def test_groq_whisper_sends_the_audio_and_reads_the_transcript() -> None:
    client = FakeGroq(
        SimpleNamespace(
            text="Hello there",
            duration=1.5,
            language="english",
            words=[
                {"word": "Hello", "start": 0.1, "end": 0.4},
                {"word": "there", "start": 0.5, "end": 0.9},
            ],
        )
    )
    stt = GroqWhisperSpeechToText(api_key="k", client=client)

    transcript = stt.transcribe(wav_bytes(), filename="answer.wav", language="en")

    assert transcript.text == "Hello there" and transcript.provider == "groq_whisper"
    assert transcript.duration_seconds == 1.5
    assert (
        client.kwargs["file"][0] == "answer.wav"
        and client.kwargs["model"] == "whisper-large-v3-turbo"
    )
    assert client.kwargs["language"] == "en" and client.kwargs["temperature"] == 0.0
    assert client.kwargs["timestamp_granularities"] == ["word", "segment"]
    assert [(w.word, w.start, w.end) for w in transcript.words] == [
        ("Hello", 0.1, 0.4),
        ("there", 0.5, 0.9),
    ]


def test_groq_whisper_reads_verbose_fields_from_sdk_models() -> None:
    class SdkModel:  # the SDK declares only `text`; extras come via to_dict()
        def to_dict(self):
            return {
                "text": "Hi",
                "duration": "2.0",
                "words": [{"word": "Hi", "start": 0, "end": 0.3}, {"word": ""}],
            }

    transcript = GroqWhisperSpeechToText(
        api_key="k", client=FakeGroq(SdkModel())
    ).transcribe(wav_bytes(), filename="a.wav", language=None)
    assert transcript.duration_seconds == 2.0 and [
        w.word for w in transcript.words
    ] == ["Hi"]


def test_groq_whisper_errors_become_provider_errors() -> None:
    stt = GroqWhisperSpeechToText(
        api_key="k", client=FakeGroq(error=TimeoutError("slow"))
    )
    with pytest.raises(SpeechProviderError, match="TimeoutError"):
        stt.transcribe(wav_bytes(), filename="answer.wav", language=None)


def test_groq_whisper_needs_a_key() -> None:
    with pytest.raises(ValueError):
        GroqWhisperSpeechToText(api_key=" ")


def test_elevenlabs_posts_the_text_with_the_key_header() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["xi-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=b"ID3 mp3 bytes")

    tts = ElevenLabsTextToSpeech(
        api_key="secret", voice_id="voice1", transport=httpx.MockTransport(handler)
    )

    audio = tts.synthesize("What is RAG?")

    assert audio.content == b"ID3 mp3 bytes" and audio.media_type == "audio/mpeg"
    assert "/v1/text-to-speech/voice1" in seen["url"] and seen["key"] == "secret"
    assert seen["body"] == {
        "text": "What is RAG?",
        "model_id": "eleven_multilingual_v2",
    }
    assert tts.cache_key == "elevenlabs:voice1:eleven_multilingual_v2"


@pytest.mark.parametrize("status", [401, 429, 500])
def test_elevenlabs_quota_and_errors_become_provider_errors(status: int) -> None:
    tts = ElevenLabsTextToSpeech(
        api_key="k",
        voice_id="v",
        transport=httpx.MockTransport(lambda r: httpx.Response(status)),
    )
    with pytest.raises(SpeechProviderError, match=str(status)):
        tts.synthesize("Q")


def test_elevenlabs_network_errors_become_provider_errors() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    tts = ElevenLabsTextToSpeech(
        api_key="k", voice_id="v", transport=httpx.MockTransport(down)
    )
    with pytest.raises(SpeechProviderError, match="ConnectError"):
        tts.synthesize("Q")


def test_local_providers_fail_softly_when_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    real_import = builtins.__import__

    def no_voice_packages(name, *args, **kwargs):
        if name in {"faster_whisper", "piper"}:
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_voice_packages)
    with pytest.raises(SpeechProviderError, match="requirements-voice.txt"):
        FasterWhisperSpeechToText().transcribe(
            wav_bytes(), filename="a.wav", language=None
        )
    with pytest.raises(SpeechProviderError, match="requirements-voice.txt"):
        PiperTextToSpeech(model_path=tmp_path / "voice.onnx").synthesize("Q")


def settings(**values) -> Settings:
    base = {
        "GROQ_API_KEY": "",
        "ELEVENLABS_API_KEY": "",
        "ELEVENLABS_VOICE_ID": "",
        "PIPER_MODEL_PATH": "",
    }
    return Settings(**{**base, **values})


def test_unusable_providers_are_left_out_of_the_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "importlib.util.find_spec", lambda name: None
    )  # no voice packages

    assert speech_to_text_providers(settings()) == ()
    assert text_to_speech_providers(settings()) == ()
    assert (
        text_to_speech_providers(settings(ELEVENLABS_API_KEY="k")) == ()
    )  # voice id missing


def test_configured_providers_keep_the_fallback_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        "importlib.util.find_spec", lambda name: object()
    )  # pretend installed
    model = tmp_path / "en_US-lessac-medium.onnx"
    model.write_bytes(b"onnx")

    stt = speech_to_text_providers(settings(GROQ_API_KEY="gk"))
    tts = text_to_speech_providers(
        settings(
            ELEVENLABS_API_KEY="ek",
            ELEVENLABS_VOICE_ID="v",
            PIPER_MODEL_PATH=str(model),
        )
    )
    only_groq = speech_to_text_providers(
        settings(GROQ_API_KEY="gk", STT_PROVIDERS="groq_whisper")
    )

    assert [p.name for p in stt] == ["faster_whisper", "groq_whisper"]
    assert [p.name for p in tts] == ["elevenlabs", "piper"]
    assert [p.name for p in only_groq] == ["groq_whisper"]


def test_unknown_provider_names_fail_fast() -> None:
    with pytest.raises(ValueError, match="STT_PROVIDERS"):
        speech_to_text_providers(settings(STT_PROVIDERS="whisperx"))
    with pytest.raises(ValueError, match="TTS_PROVIDERS"):
        text_to_speech_providers(settings(TTS_PROVIDERS="espeak"))


def test_faster_whisper_loads_once_and_joins_segments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    from types import ModuleType

    loads: list[tuple] = []
    prompts: list[str | None] = []

    class WhisperModel:
        def __init__(self, size, *, device, compute_type):
            loads.append((size, device, compute_type))

        def transcribe(
            self, stream, *, language, vad_filter, word_timestamps, initial_prompt
        ):
            assert (
                stream.read(4) == b"RIFF"
                and vad_filter is True
                and word_timestamps is True
            )
            prompts.append(initial_prompt)
            word = lambda w, s, e: SimpleNamespace(word=w, start=s, end=e)  # noqa: E731
            segments = iter(
                [
                    SimpleNamespace(
                        text=" Retrieval ", words=[word(" Retrieval", 0.0, 0.5)]
                    ),
                    SimpleNamespace(
                        text="grounds it. ",
                        words=[word(" grounds", 1.5, 1.8), word(" it.", 1.8, 2.0)],
                    ),
                ]
            )
            return segments, SimpleNamespace(duration=3.2, language=language or "en")

    module = ModuleType("faster_whisper")
    module.WhisperModel = WhisperModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    stt = FasterWhisperSpeechToText(model_size="tiny")

    first = stt.transcribe(wav_bytes(), filename="a.wav", language="en")
    stt.transcribe(wav_bytes(), filename="a.wav", language="tr")

    assert first.text == "Retrieval grounds it." and first.duration_seconds == 3.2
    assert [w.word for w in first.words] == ["Retrieval", "grounds", "it."]
    assert first.words[1].start == 1.5
    # The filler-keeping prompt is English; it is not used for Turkish.
    assert prompts[0] and "Umm" in prompts[0] and prompts[1] is None
    assert loads == [("tiny", "cpu", "int8")]  # model loaded lazily, once
