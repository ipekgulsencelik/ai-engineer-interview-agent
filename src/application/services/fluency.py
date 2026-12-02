"""Speech fluency of a spoken answer (Faz 5 stretch: delivery feedback).

Measured from the transcript and its word timings:

- speaking rate: words per minute between the first and the last word, so
  silence before starting and after finishing does not count;
- pauses: silences between consecutive words of at least PAUSE_SECONDS,
  how many were long (LONG_PAUSE_SECONDS) and the longest one;
- filler words per 100 words (English or Turkish list).

This is delivery feedback only. It never changes the technical score: the
rubric (decision: technical accuracy 40 / depth 35 / communication 25)
grades the answer's content, from the transcript like a typed answer.
Without word timings (some providers) only the filler count and, when the
audio duration is known, an approximate rate are reported.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from src.application.ports.speech import TimedWord, Transcript

PAUSE_SECONDS = 0.7
LONG_PAUSE_SECONDS = 2.0
# Conversational interview speech is usually ~120-160 words per minute.
SLOW_WPM = 110
FAST_WPM = 170
FILLERS_OK_PER_100 = 3.0
FILLERS_HIGH_PER_100 = 6.0
MIN_WORDS = 8  # below this, rates and ratios are not meaningful

# Multi-word fillers first, so "you know" is not also counted as "you".
FILLERS = {
    "en": (
        "you know",
        "i mean",
        "sort of",
        "kind of",
        "um",
        "umm",
        "uh",
        "uhh",
        "erm",
        "er",
        "ah",
        "hmm",
        "mm",
        "like",
        "basically",
        "actually",
        "literally",
    ),
    "tr": ("ıı", "ııı", "ee", "eee", "hmm", "şey", "yani", "hani", "işte", "aslında", "falan"),
}

_WORD = re.compile(r"[\w']+", re.UNICODE)


@dataclass(frozen=True, slots=True)
class FluencyReport:
    words: int
    speaking_seconds: float | None
    words_per_minute: float | None
    pauses: int
    long_pauses: int
    longest_pause_seconds: float | None
    fillers: int
    fillers_per_100_words: float | None
    top_fillers: tuple[tuple[str, int], ...]
    timed: bool  # word timings were available
    tips: tuple[str, ...]


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _WORD.findall(text)]


def count_fillers(text: str, language: str | None = None) -> Counter[str]:
    """Filler words in the text; multi-word fillers are matched as phrases."""
    lang = "tr" if (language or "").lower().startswith(("tr", "turkish")) else "en"
    tokens = _tokens(text)
    counts: Counter[str] = Counter()
    used = [False] * len(tokens)
    for filler in sorted(FILLERS[lang], key=lambda f: -len(f.split())):
        parts = filler.split()
        size = len(parts)
        for start in range(len(tokens) - size + 1):
            if tokens[start : start + size] == parts and not any(used[start : start + size]):
                counts[filler] += 1
                for i in range(start, start + size):
                    used[i] = True
    return counts


def _pauses(words: Sequence[TimedWord]) -> list[float]:
    gaps = []
    for previous, current in zip(words, words[1:], strict=False):
        gap = current.start - previous.end
        if gap >= PAUSE_SECONDS:
            gaps.append(round(gap, 2))
    return gaps


def analyze_fluency(transcript: Transcript) -> FluencyReport:
    words = [w for w in transcript.words if w.end >= w.start]
    timed = len(words) >= 2
    count = len(_tokens(transcript.text))
    fillers = count_fillers(transcript.text, transcript.language)
    filler_total = sum(fillers.values())

    speaking: float | None = None
    if timed:
        speaking = max(words[-1].end - words[0].start, 0.0)
    elif transcript.duration_seconds:
        speaking = float(transcript.duration_seconds)  # includes silence: approximate
    rate = round(count / speaking * 60, 1) if speaking and count >= MIN_WORDS else None
    pauses = _pauses(words) if timed else []
    per_100 = round(filler_total / count * 100, 1) if count >= MIN_WORDS else None

    tips: list[str] = []
    if rate is not None and rate < SLOW_WPM:
        tips.append(f"Slow pace ({rate:.0f} words/min): aim for about 120-160 with shorter sentences.")
    elif rate is not None and rate > FAST_WPM:
        tips.append(f"Fast pace ({rate:.0f} words/min): slow down so key points land.")
    if per_100 is not None and per_100 > FILLERS_HIGH_PER_100:
        tips.append(
            f"Many filler words ({per_100:.0f} per 100 words): pause silently instead of saying them."
        )
    elif per_100 is not None and per_100 > FILLERS_OK_PER_100:
        tips.append(f"Some filler words ({per_100:.0f} per 100 words).")
    long_pauses = [p for p in pauses if p >= LONG_PAUSE_SECONDS]
    if len(long_pauses) >= 2:
        tips.append(
            f"{len(long_pauses)} long pauses: structure the answer first (definition, how it works, trade-offs)."
        )

    return FluencyReport(
        words=count,
        speaking_seconds=round(speaking, 1) if speaking is not None else None,
        words_per_minute=rate,
        pauses=len(pauses),
        long_pauses=len(long_pauses),
        longest_pause_seconds=max(pauses) if pauses else None,
        fillers=filler_total,
        fillers_per_100_words=per_100,
        top_fillers=tuple(fillers.most_common(3)),
        timed=timed,
        tips=tuple(tips),
    )
