"""Speech fluency: rate, pauses and filler words from a timed transcript."""

from __future__ import annotations

import pytest

from src.application.ports.speech import TimedWord, Transcript
from src.application.services.fluency import (
    LONG_PAUSE_SECONDS,
    PAUSE_SECONDS,
    analyze_fluency,
    count_fillers,
)


def timed(text: str, *, step: float = 0.4, gaps: dict[int, float] | None = None) -> Transcript:
    """Words of `step` seconds each; gaps[i] inserts silence before word i."""
    words, t = [], 0.5  # leading silence must not count
    for i, word in enumerate(text.split()):
        t += (gaps or {}).get(i, 0.0)
        words.append(TimedWord(word=word, start=t, end=t + step))
        t += step
    return Transcript(text=text, provider="fake", duration_seconds=t + 3.0, language="en", words=tuple(words))


ANSWER = (
    "Retrieval augmented generation fetches relevant chunks from a vector store and "
    "puts them in the prompt so the model answers from that context"
)


def test_rate_counts_only_the_time_spent_speaking() -> None:
    report = analyze_fluency(timed(ANSWER, step=0.4))  # 0.4 s per word = 150 wpm

    assert report.timed and report.words == 23
    assert report.words_per_minute == pytest.approx(150, abs=0.5)
    assert report.pauses == 0 and report.longest_pause_seconds is None
    assert report.tips == ()


def test_pauses_and_long_pauses_are_measured_between_words() -> None:
    report = analyze_fluency(timed(ANSWER, gaps={3: PAUSE_SECONDS + 0.1, 8: 2.5, 15: 3.0}))

    assert report.pauses == 3 and report.long_pauses == 2
    assert report.longest_pause_seconds == 3.0
    assert any("2 long pauses" in tip for tip in report.tips)
    assert LONG_PAUSE_SECONDS <= 2.5


@pytest.mark.parametrize(
    ("step", "expected"),
    [(0.8, "Slow pace"), (0.25, "Fast pace")],
)
def test_pace_tips(step: float, expected: str) -> None:
    report = analyze_fluency(timed(ANSWER, step=step))
    assert any(tip.startswith(expected) for tip in report.tips)


def test_filler_words_including_phrases() -> None:
    text = "Um so you know RAG is uh like basically retrieval and uh you know generation I mean"
    counts = count_fillers(text)

    assert counts == {"you know": 2, "uh": 2, "um": 1, "like": 1, "basically": 1, "i mean": 1}
    report = analyze_fluency(Transcript(text=text, provider="fake", language="en"))
    assert report.fillers == 8 and report.top_fillers[0][1] == 2
    assert any("filler words" in tip for tip in report.tips)


def test_turkish_fillers_use_the_turkish_list() -> None:
    text = "Şey yani RAG aslında hani bilgiyi getirip modele veriyor işte ıı"
    counts = count_fillers(text, "tr")

    assert counts == {"şey": 1, "yani": 1, "aslında": 1, "hani": 1, "işte": 1, "ıı": 1}
    assert count_fillers("I mean like", "tr") == {}


def test_without_word_timings_the_rate_is_approximate_and_pauses_unknown() -> None:
    report = analyze_fluency(Transcript(text=ANSWER, provider="groq", duration_seconds=9.2))

    assert report.timed is False and report.pauses == 0
    assert report.words_per_minute == pytest.approx(23 / 9.2 * 60, abs=0.1)


def test_short_answers_get_no_rates() -> None:
    report = analyze_fluency(timed("Yes I think so"))
    assert report.words_per_minute is None and report.fillers_per_100_words is None and report.tips == ()
