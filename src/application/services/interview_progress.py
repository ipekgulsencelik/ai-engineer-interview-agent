"""Per-user interview history and progress over time (Faz 4).

Pure functions over sessions the caller has already authorized and loaded;
no storage access here.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import mean

from src.application.services.interview_session_service import InterviewSession

# A change smaller than this (in 0-10 points) between the first and the latest
# score of a category is "steady".
TREND_POINTS = 0.5


@dataclass(frozen=True, slots=True)
class OwnedSession:
    session_id: str
    started_at: datetime
    session: InterviewSession


@dataclass(frozen=True, slots=True)
class SessionSummary:
    session_id: str
    started_at: datetime
    finished: bool
    answered: int
    max_questions: int
    final_level: str
    average_score: float | None
    category_scores: dict[str, float]


@dataclass(frozen=True, slots=True)
class CategoryPoint:
    session_id: str
    started_at: datetime
    average_score: float


@dataclass(frozen=True, slots=True)
class CategoryProgress:
    category: str
    points: tuple[CategoryPoint, ...]
    first_score: float
    latest_score: float
    change: float
    trend: str  # improving | declining | steady | single


@dataclass(frozen=True, slots=True)
class Progress:
    sessions_with_answers: int
    categories: tuple[CategoryProgress, ...]
    weakest_categories: tuple[str, ...]


def started_at(created_at_epoch: int) -> datetime:
    return datetime.fromtimestamp(created_at_epoch, tz=UTC)


def _category_scores(session: InterviewSession) -> dict[str, float]:
    by_category: dict[str, list[float]] = defaultdict(list)
    for turn in session.turns:
        by_category[str(turn.question.category)].append(float(turn.evaluation.score))
    return {
        category: round(mean(scores), 2)
        for category, scores in sorted(by_category.items())
    }


def summarize(owned: OwnedSession) -> SessionSummary:
    s = owned.session
    scores = s.scores
    return SessionSummary(
        session_id=owned.session_id,
        started_at=owned.started_at,
        finished=s.is_finished,
        answered=len(s.turns),
        max_questions=s.max_questions,
        final_level=str(s.current_level),
        average_score=round(mean(scores), 2) if scores else None,
        category_scores=_category_scores(s),
    )


def build_progress(sessions: Sequence[OwnedSession], *, weakest: int = 3) -> Progress:
    """Category scores across sessions, oldest first, and the weakest areas.

    Sessions are ordered by started_at; sessions with the same timestamp
    (one-second resolution) keep their input order, so pass them oldest first.
    A session contributes to a category only if it answered questions there.
    The weakest categories are ranked by their latest score, which is what a
    spaced-repetition step should revisit first.
    """
    ordered = sorted(sessions, key=lambda o: o.started_at)  # stable
    points: dict[str, list[CategoryPoint]] = defaultdict(list)
    used = 0
    for owned in ordered:
        scores = _category_scores(owned.session)
        if scores:
            used += 1
        for category, score in scores.items():
            points[category].append(
                CategoryPoint(
                    session_id=owned.session_id,
                    started_at=owned.started_at,
                    average_score=score,
                )
            )

    categories = []
    for category, series in sorted(points.items()):
        first, latest = series[0].average_score, series[-1].average_score
        change = round(latest - first, 2)
        if len(series) == 1:
            trend = "single"
        elif change >= TREND_POINTS:
            trend = "improving"
        elif change <= -TREND_POINTS:
            trend = "declining"
        else:
            trend = "steady"
        categories.append(
            CategoryProgress(
                category=category,
                points=tuple(series),
                first_score=first,
                latest_score=latest,
                change=change,
                trend=trend,
            )
        )

    weakest_categories = tuple(
        c.category
        for c in sorted(categories, key=lambda c: (c.latest_score, c.category))[
            :weakest
        ]
    )
    return Progress(
        sessions_with_answers=used,
        categories=tuple(categories),
        weakest_categories=weakest_categories,
    )
