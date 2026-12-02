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
    captions = [c.value for c in at.caption]
    assert any(
        "160 words/min · 2 pauses (longest 2.4 s) · 3 filler words (um ×2, like ×1)"
        in c
        for c in captions
    )
    assert any("Many filler words" in c for c in captions)


def test_failed_transcription_keeps_the_text_answer_working() -> None:
    at = AppTest.from_function(_on_failing, default_timeout=30).run()
    at.toggle[0].set_value(True).run()
    next(b for b in at.button if b.label == "Transcribe recording").click().run()

    assert not at.exception
    assert any("Type your answer instead" in w.value for w in at.warning)
    assert at.text_area[0].label == "Your answer" and not at.get("audio")


def test_delivery_summary_weights_answers_by_words() -> None:
    from src.ui.components.voice_controls import delivery_summary, describe_delivery

    by_question = {
        "q1": {
            "words": 40,
            "speaking_seconds": 15.0,
            "words_per_minute": 160.0,
            "fillers": 3,
            "long_pauses": 1,
        },
        "q2": {
            "words": 20,
            "speaking_seconds": 15.0,
            "words_per_minute": 80.0,
            "fillers": 0,
            "long_pauses": 2,
        },
        "q3": {"words": 0},
    }

    assert delivery_summary(by_question) == {
        "answers": 2,
        "words_per_minute": 120.0,  # 60 words in 30 s, not the mean of 160 and 80
        "fillers_per_100_words": 5.0,
        "long_pauses": 3,
    }
    assert delivery_summary({}) is None
    untimed = {
        "words": 30,
        "words_per_minute": 150.0,
        "timed": False,
        "fillers": 1,
        "top_fillers": [],
    }
    assert describe_delivery(untimed) == "~150 words/min · 1 filler word"


def test_delivery_covers_every_recording_of_one_answer() -> None:
    from src.ui.components.voice_controls import (
        delivery_summary,
        describe_delivery,
        merge_fluency,
    )

    first = {
        "words": 30,
        "speaking_seconds": 12.0,
        "words_per_minute": 150.0,
        "pauses": 2,
        "long_pauses": 1,
        "longest_pause_seconds": 2.2,
        "fillers": 2,
        "fillers_per_100_words": 6.7,
        "top_fillers": [{"word": "um", "count": 2}],
        "timed": True,
        "tips": ["first tip"],
    }
    second = {
        "words": 5,
        "speaking_seconds": 3.0,
        "words_per_minute": None,
        "pauses": 1,
        "long_pauses": 0,
        "longest_pause_seconds": 0.8,
        "fillers": 1,
        "fillers_per_100_words": None,
        "top_fillers": [{"word": "like", "count": 1}],
        "timed": True,
        "tips": [],
    }

    merged = merge_fluency(first, second)
    third = merge_fluency(
        merged, {**second, "timed": False, "top_fillers": [{"word": "um", "count": 1}]}
    )

    assert merged["words"] == 35 and merged["speaking_seconds"] == 15.0
    assert (
        merged["words_per_minute"] == 140.0
    )  # 35 words in 15 s, the short part included
    assert (
        merged["pauses"],
        merged["long_pauses"],
        merged["longest_pause_seconds"],
    ) == (3, 1, 2.2)
    assert merged["fillers"] == 3 and merged["fillers_per_100_words"] == 8.6
    assert merged["top_fillers"] == [
        {"word": "um", "count": 2},
        {"word": "like", "count": 1},
    ]
    assert merged["recordings"] == 2 and merged["tips"] == []
    assert third["recordings"] == 3 and third["timed"] is False
    assert third["top_fillers"][0] == {"word": "um", "count": 3}
    assert describe_delivery(merged).endswith("2 recordings")
    assert delivery_summary({"q1": merged})["fillers_per_100_words"] == 8.6


def test_two_recordings_on_the_page_add_up() -> None:
    at = AppTest.from_function(_on, default_timeout=30).run()
    at.toggle[0].set_value(True).run()
    for _ in range(2):
        next(b for b in at.button if b.label == "Transcribe recording").click().run()

    assert not at.exception
    assert at.text_area[0].value == "RAG retrieves context first RAG retrieves context first"
    assert any("6 filler words" in c.value and "2 recordings" in c.value for c in at.caption)
