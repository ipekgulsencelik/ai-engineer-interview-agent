"""History summaries and per-category progress over sessions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.application.services.interview_progress import (
    OwnedSession,
    build_progress,
    summarize,
)
from tests.application.services.test_interview_session_service import make_service, run

T0 = datetime(2026, 11, 1, tzinfo=UTC)


def session_with(scores: list[float], *, level: str = "MID"):
    service = make_service(scores)
    session = service.start_session(starting_level=level, max_questions=len(scores))
    session, _ = run(service, session, len(scores))
    return session


def owned(sid: str, days: int, scores: list[float]) -> OwnedSession:
    return OwnedSession(
        session_id=sid,
        started_at=T0 + timedelta(days=days),
        session=session_with(scores),
    )


def test_summary_of_a_finished_interview() -> None:
    summary = summarize(owned("s1", 0, [6, 8]))

    assert summary.finished and summary.answered == 2 and summary.max_questions == 2
    assert summary.average_score == 7.0
    assert sum(1 for _ in summary.category_scores) == 2


def test_progress_orders_sessions_by_time_and_marks_trends() -> None:
    # Given out of order: progress must follow started_at, not input order.
    later = owned("late", 10, [9] * 8)
    earlier = owned("early", 0, [3] * 8)

    progress = build_progress([later, earlier])

    assert progress.sessions_with_answers == 2
    for category in progress.categories:
        assert [p.session_id for p in category.points] == ["early", "late"]
        assert category.trend == "improving" and category.change == 6.0


def test_declining_steady_and_single_trends() -> None:
    declining = build_progress([owned("a", 0, [8]), owned("b", 1, [2])])
    steady = build_progress([owned("a", 0, [6]), owned("b", 1, [6.2])])
    single = build_progress([owned("a", 0, [6])])

    # The same first category is asked in both sessions (same rules, same bank).
    assert {c.trend for c in declining.categories if len(c.points) == 2} == {
        "declining"
    }
    assert {c.trend for c in steady.categories if len(c.points) == 2} == {"steady"}
    assert {c.trend for c in single.categories} == {"single"}


def test_weakest_categories_use_the_latest_score() -> None:
    progress = build_progress([owned("a", 0, [9, 2, 5, 7, 8, 6, 4, 3])], weakest=3)

    latest = {c.category: c.latest_score for c in progress.categories}
    assert [latest[c] for c in progress.weakest_categories] == [2, 3, 4]


def test_sessions_without_answers_do_not_count() -> None:
    service = make_service([])
    empty = service.start_session(max_questions=3)

    progress = build_progress(
        [OwnedSession(session_id="e", started_at=T0, session=empty)]
    )

    assert progress.sessions_with_answers == 0 and progress.categories == ()
    assert (
        summarize(
            OwnedSession(session_id="e", started_at=T0, session=empty)
        ).average_score
        is None
    )
