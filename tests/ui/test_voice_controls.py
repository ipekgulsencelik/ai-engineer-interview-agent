"""Voice mode on the interview page (Faz 5): optional, text always works."""

from __future__ import annotations

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402


def _off() -> None:
    from tests.ui.voice_page_app import page

    page({"enabled": False, "speech_to_text": False, "text_to_speech": False})


def _api_down() -> None:
    from tests.ui.voice_page_app import page

    page(None)


def _on() -> None:
    from tests.ui.voice_page_app import page

    page(
        {"enabled": True, "speech_to_text": True, "text_to_speech": True},
        recording=b"RIFF....WAVEfmt ",
    )


def _on_failing() -> None:
    from tests.ui.voice_page_app import page

    page(
        {"enabled": True, "speech_to_text": True, "text_to_speech": False},
        recording=b"RIFF....WAVEfmt ",
        transcribe_error=True,
    )


@pytest.mark.parametrize("app", [_off, _api_down])
def test_no_voice_toggle_when_voice_is_off_or_unknown(app) -> None:
    at = AppTest.from_function(app, default_timeout=30).run()

    assert not at.exception
    assert len(at.toggle) == 0
    assert at.text_area[0].label == "Your answer"  # text mode always there


def test_voice_mode_reads_the_question_and_fills_the_answer_box() -> None:
    at = AppTest.from_function(_on, default_timeout=30).run()
    assert at.toggle[0].value is False  # text is the default
    assert not at.get("audio")

    at.toggle[0].set_value(True).run()
    assert not at.exception
    assert at.get("audio") and at.session_state["audio_requests"] == 1

    next(b for b in at.button if b.label == "Transcribe recording").click().run()

    assert not at.exception
    assert at.session_state["uploaded"] == b"RIFF....WAVEfmt "
    assert (
        at.text_area[0].value == "RAG retrieves context first"
    )  # editable before submit
    assert at.session_state["audio_requests"] == 1  # question audio fetched once


def test_failed_transcription_keeps_the_text_answer_working() -> None:
    at = AppTest.from_function(_on_failing, default_timeout=30).run()
    at.toggle[0].set_value(True).run()
    next(b for b in at.button if b.label == "Transcribe recording").click().run()

    assert not at.exception
    assert any("Type your answer instead" in w.value for w in at.warning)
    assert at.text_area[0].label == "Your answer" and not at.get("audio")
