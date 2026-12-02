"""Voice interview API (Faz 5): transcription, question audio, boundaries."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.api.security.candidate_admission_gate import _workload  # noqa: E402
from src.api.security.production_exposure_boundary import production_route_allowed  # noqa: E402
from src.application.security.candidate_admission import CandidateOperation  # noqa: E402
from src.config.settings import settings  # noqa: E402
from src.infrastructure.containers.service_container import ServiceContainer  # noqa: E402
from tests.api.test_interview_ownership_api import BASE, KEY, auth  # noqa: E402
from tests.speech_fakes import FakeSTT, FakeTTS, wav_bytes  # noqa: E402

VOICE = "/api/v1/voice"


def voice_app(
    folder: Path,
    *,
    enabled: bool = True,
    secure: bool = True,
    stt=None,
    tts=None,
) -> TestClient:
    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory="/nonexistent-market-data",
            interview_db_path=folder / "interviews.sqlite",
            interview_auth_enabled=secure,
            interview_auth_key=KEY if secure else None,
            interview_ownership_db_path=folder / "owners.sqlite",
            voice_enabled=enabled,
            speech_to_text_providers=(FakeSTT(),) if stt is None else stt,
            text_to_speech_providers=(FakeTTS(),) if tts is None else tts,
            voice_cache_directory=folder / "voice-cache",
        )

    return TestClient(create_app(container_factory=factory))


def upload(audio: bytes, **form):
    return {"files": {"audio": ("answer.wav", audio, "audio/wav")}, "data": form}


def test_spoken_answer_is_transcribed_and_submitted_as_text(tmp_path: Path) -> None:
    with voice_app(tmp_path) as client:
        started = client.post(BASE, json={"max_questions": 2}, headers=auth()).json()
        heard = client.post(f"{VOICE}/transcriptions", **upload(wav_bytes(), language="en"), headers=auth())
        assert heard.status_code == 200, heard.text
        transcript = heard.json()
        # The candidate may edit the transcript; it goes through the text path.
        answered = client.post(
            f"{BASE}/{started['session_id']}/answers", json={"answer": transcript["text"]}, headers=auth()
        )

    fluency = transcript.pop("fluency")
    assert transcript == {
        "text": "retrieval grounds the answer",
        "provider": "fake_stt",
        "duration_seconds": 0.2,
        "language": "en",
    }
    assert fluency["words"] == 4 and fluency["timed"] is False
    assert fluency["words_per_minute"] is None  # too short to rate
    assert answered.status_code == 200


def test_question_audio_for_bank_questions_only(tmp_path: Path) -> None:
    tts = FakeTTS()
    with voice_app(tmp_path, tts=(tts,)) as client:
        question = client.post(BASE, json={"max_questions": 1}, headers=auth()).json()["question"]
        first = client.get(f"{VOICE}/questions/{question['id']}/speech", headers=auth())
        second = client.get(f"{VOICE}/questions/{question['id']}/speech", headers=auth())
        unknown = client.get(f"{VOICE}/questions/no_such_question_999/speech", headers=auth())

    assert first.status_code == 200 and first.headers["content-type"] == "audio/mpeg"
    assert first.content == second.content and tts.calls == [question["text"]]  # cached
    assert first.headers["cache-control"].startswith("private")
    assert unknown.status_code == 404


def test_voice_status_reports_what_works(tmp_path: Path) -> None:
    with voice_app(tmp_path, tts=()) as client:
        on = client.get(f"{VOICE}/status", headers=auth()).json()
    with voice_app(tmp_path, enabled=False) as client:
        off = client.get(f"{VOICE}/status", headers=auth()).json()

    assert on == {"enabled": True, "speech_to_text": True, "text_to_speech": False}
    assert off == {"enabled": False, "speech_to_text": False, "text_to_speech": False}


def test_voice_is_off_by_default_and_answers_404(tmp_path: Path) -> None:
    with voice_app(tmp_path, enabled=False) as client:
        assert client.post(f"{VOICE}/transcriptions", **upload(wav_bytes()), headers=auth()).status_code == 404
        assert client.get(f"{VOICE}/questions/q/speech", headers=auth()).status_code == 404


def test_non_audio_and_unavailable_providers(tmp_path: Path) -> None:
    with voice_app(tmp_path, stt=(FakeSTT(fail=True),), tts=(FakeTTS(fail=True),)) as client:
        pdf = client.post(f"{VOICE}/transcriptions", **upload(b"%PDF-1.7 pretending to be audio"), headers=auth())
        down = client.post(f"{VOICE}/transcriptions", **upload(wav_bytes()), headers=auth())
        question = client.post(BASE, json={"max_questions": 1}, headers=auth()).json()["question"]
        no_tts = client.get(f"{VOICE}/questions/{question['id']}/speech", headers=auth())

    assert pdf.status_code == 415
    assert down.status_code == 503 and "type your answer" in down.json()["detail"]
    assert no_tts.status_code == 503


def test_silence_is_not_an_answer(tmp_path: Path) -> None:
    with voice_app(tmp_path, stt=(FakeSTT(text="   "),)) as client:
        response = client.post(f"{VOICE}/transcriptions", **upload(wav_bytes()), headers=auth())
    assert response.status_code == 422


def test_unsupported_language_is_rejected(tmp_path: Path) -> None:
    with voice_app(tmp_path) as client:
        response = client.post(f"{VOICE}/transcriptions", **upload(wav_bytes(), language="xx"), headers=auth())
    assert response.status_code == 422


def test_voice_requires_sign_in_before_the_body_is_read(tmp_path: Path) -> None:
    stt = FakeSTT()
    with voice_app(tmp_path, stt=(stt,)) as client:
        assert client.post(f"{VOICE}/transcriptions", **upload(wav_bytes())).status_code == 401
        assert client.get(f"{VOICE}/questions/q/speech").status_code == 401
        assert client.get(f"{VOICE}/status").status_code == 401
    assert stt.calls == []


def test_oversized_audio_is_stopped_at_the_transport_gate(tmp_path: Path) -> None:
    stt = FakeSTT()
    too_big = wav_bytes()[:44] + b"\x00" * (12 * 1024 * 1024)
    with voice_app(tmp_path, stt=(stt,)) as client:
        response = client.post(f"{VOICE}/transcriptions", **upload(too_big), headers=auth())
    assert response.status_code == 413 and "Audio upload" in response.json()["detail"]
    assert stt.calls == []


def test_audio_over_the_file_limit_but_under_the_transport_limit(tmp_path: Path) -> None:
    stt = FakeSTT()
    big = wav_bytes()[:44] + b"\x00" * (10 * 1024 * 1024)
    with voice_app(tmp_path, stt=(stt,)) as client:
        response = client.post(f"{VOICE}/transcriptions", **upload(big), headers=auth())
    assert response.status_code == 413 and stt.calls == []


def test_demo_mode_without_sign_in_can_use_voice(tmp_path: Path) -> None:
    with voice_app(tmp_path, secure=False) as client:
        response = client.post(f"{VOICE}/transcriptions", **upload(wav_bytes()))
    assert response.status_code == 200


def test_production_denies_the_voice_surface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENV", "production")
    stt = FakeSTT()
    with voice_app(tmp_path, stt=(stt,)) as client:
        transcription = client.post(f"{VOICE}/transcriptions", **upload(wav_bytes()), headers=auth())
        speech = client.get(f"{VOICE}/questions/q/speech", headers=auth())
    assert transcription.status_code == speech.status_code == 404 and stt.calls == []
    for method, path in (("POST", f"{VOICE}/transcriptions"), ("GET", f"{VOICE}/status")):
        assert production_route_allowed(method, path) is False


def test_voice_workloads_are_admission_controlled() -> None:
    assert _workload("POST", "/api/v1/voice/transcriptions") is CandidateOperation.VOICE_TRANSCRIPTION
    assert _workload("GET", "/api/v1/voice/questions/rag_mid_001/speech") is CandidateOperation.VOICE_SPEECH
    assert _workload("GET", "/api/v1/voice/questions/a/b/speech") is None
    assert _workload("POST", "/api/v1/voice/questions/rag_mid_001/speech") is None
    assert _workload("GET", "/api/v1/voice/status") is None


def test_transcription_reports_delivery_from_word_timings(tmp_path: Path) -> None:
    from src.application.ports.speech import TimedWord, Transcript

    class TimedSTT(FakeSTT):
        def transcribe(self, audio, *, filename, language):
            text = "Um RAG uh retrieves relevant chunks and like grounds the generated answer in them"
            words = []
            t = 0.0
            for i, word in enumerate(text.split()):
                t += 2.5 if i == 7 else 0.0  # one long pause
                words.append(TimedWord(word=word, start=t, end=t + 0.4))
                t += 0.4
            return Transcript(text=text, provider="timed", language="en", words=tuple(words))

    with voice_app(tmp_path, stt=(TimedSTT(),)) as client:
        body = client.post(f"{VOICE}/transcriptions", **upload(wav_bytes()), headers=auth()).json()

    fluency = body["fluency"]
    assert fluency["timed"] is True and fluency["words"] == 14
    assert fluency["pauses"] == fluency["long_pauses"] == 1 and fluency["longest_pause_seconds"] == 2.5
    assert fluency["fillers"] == 3
    assert {f["word"] for f in fluency["top_fillers"]} == {"um", "uh", "like"}
    assert any("filler words" in tip for tip in fluency["tips"])
