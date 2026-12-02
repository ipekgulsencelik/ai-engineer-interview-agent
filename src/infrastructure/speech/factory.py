"""Build the configured speech provider chains (decision 17).

Providers are listed in settings in fallback order. A provider that cannot
work in this deployment (no API key, no model file, package not installed)
is left out here, so requests never wait on it. Runtime failures (quota,
network, bad audio) are handled per request by the fallback chain.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from src.application.ports.speech import SpeechToText, TextToSpeech
from src.config.settings import Settings
from src.shared.logging.logger import logger


def _names(value: str) -> list[str]:
    return [name.strip().lower() for name in value.split(",") if name.strip()]


def speech_to_text_providers(settings: Settings) -> tuple[SpeechToText, ...]:
    providers: list[SpeechToText] = []
    for name in _names(settings.STT_PROVIDERS):
        if name == "faster_whisper":
            if importlib.util.find_spec("faster_whisper") is None:
                logger.info("faster-whisper not installed; skipping local STT.")
                continue
            from src.infrastructure.speech.faster_whisper_stt import FasterWhisperSpeechToText

            providers.append(FasterWhisperSpeechToText(model_size=settings.FASTER_WHISPER_MODEL))
        elif name == "groq_whisper":
            if not settings.GROQ_API_KEY.strip():
                logger.info("GROQ_API_KEY not set; skipping Groq Whisper.")
                continue
            from src.infrastructure.speech.groq_whisper_stt import GroqWhisperSpeechToText

            providers.append(
                GroqWhisperSpeechToText(api_key=settings.GROQ_API_KEY, model=settings.GROQ_WHISPER_MODEL)
            )
        else:
            raise ValueError(f"Unknown STT provider in STT_PROVIDERS: {name!r}")
    return tuple(providers)


def text_to_speech_providers(settings: Settings) -> tuple[TextToSpeech, ...]:
    providers: list[TextToSpeech] = []
    for name in _names(settings.TTS_PROVIDERS):
        if name == "elevenlabs":
            key = settings.ELEVENLABS_API_KEY.get_secret_value()
            if not key.strip() or not settings.ELEVENLABS_VOICE_ID.strip():
                logger.info("ElevenLabs key or voice not set; skipping ElevenLabs.")
                continue
            from src.infrastructure.speech.elevenlabs_tts import ElevenLabsTextToSpeech

            providers.append(
                ElevenLabsTextToSpeech(
                    api_key=key, voice_id=settings.ELEVENLABS_VOICE_ID, model=settings.ELEVENLABS_MODEL
                )
            )
        elif name == "piper":
            path = settings.PIPER_MODEL_PATH.strip()
            if not path or not Path(path).is_file() or importlib.util.find_spec("piper") is None:
                logger.info("Piper voice model or package missing; skipping piper.")
                continue
            from src.infrastructure.speech.piper_tts import PiperTextToSpeech

            providers.append(PiperTextToSpeech(model_path=path))
        else:
            raise ValueError(f"Unknown TTS provider in TTS_PROVIDERS: {name!r}")
    return tuple(providers)
