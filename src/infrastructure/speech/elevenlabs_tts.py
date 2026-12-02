"""Text-to-speech through ElevenLabs (decision 17 primary: voice quality)."""

from __future__ import annotations

import httpx

from src.application.ports.speech import SpeechAudio, SpeechProviderError

API_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
DEFAULT_MODEL = "eleven_multilingual_v2"
TIMEOUT_SECONDS = 30.0
MAX_AUDIO_BYTES = 5 * 1024 * 1024


class ElevenLabsTextToSpeech:
    name = "elevenlabs"

    def __init__(
        self,
        *,
        api_key: str,
        voice_id: str,
        model: str = DEFAULT_MODEL,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip() or not voice_id.strip():
            raise ValueError("ElevenLabs needs ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID.")
        self._api_key = api_key
        self._voice_id = voice_id
        self._model = model
        self._transport = transport
        self.cache_key = f"{self.name}:{voice_id}:{model}"

    def synthesize(self, text: str) -> SpeechAudio:
        try:
            with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport) as client:
                response = client.post(
                    API_URL.format(voice_id=self._voice_id),
                    headers={"xi-api-key": self._api_key, "accept": "audio/mpeg"},
                    params={"output_format": "mp3_44100_128"},
                    json={"text": text, "model_id": self._model},
                )
        except httpx.HTTPError as exc:
            raise SpeechProviderError(f"ElevenLabs request failed ({type(exc).__name__}).") from exc
        if response.status_code != 200:
            # Quota exhausted (401/429) is the common case on the free tier.
            raise SpeechProviderError(f"ElevenLabs returned HTTP {response.status_code}.")
        content = response.content
        if not content or len(content) > MAX_AUDIO_BYTES:
            raise SpeechProviderError("ElevenLabs returned no or oversized audio.")
        return SpeechAudio(content=content, media_type="audio/mpeg", provider=self.name)
