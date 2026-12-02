"""Spaced repetition: Leitner-style schedule over weak questions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.application.graph.session_codec import session_from_dict, session_to_dict
from src.application.services.interview_progress import OwnedSession
from src.application.services.interview_session_service import InterviewSessionError
from src.application.services.spaced_repetition import (
    GRADUATION_STREAK,
    INTERVAL_DAYS,
    build_review_plan,
)
from tests.application.services.test_interview_session_service import make_service, run

T0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


def interview(
    scores: list[float], *, reviews: tuple[str, ...] = (), sid: str, day: float
) -> OwnedSession:
    service = make_service(scores)
    session = service.start_session(
        starting_level="MID", max_questions=len(scores), review_question_ids=reviews
    )
    session, _ = run(service, session, len(scores))
    return OwnedSession(
        session_id=sid, started_at=T0 + timedelta(days=day), session=session
    )


def ids(owned: OwnedSession) -> list[str]:
    return [t.question.id for t in owned.session.turns]


def test_only_questions_that_scored_below_pass_enter_the_deck() -> None:
    first = interview([4, 9, 6], sid="a", day=0)
    weak, strong, partial = ids(first)

    plan = build_review_plan([first], now=T0 + timedelta(days=1))

    assert [i.question_id for i in plan.due] == [weak, partial]  # lowest score first
    assert strong not in {i.question_id for i in (*plan.due, *plan.upcoming)}
    assert plan.due[0].due_at == T0 + timedelta(days=INTERVAL_DAYS[0])
    assert plan.due[0].last.score == 4 and plan.due[0].streak == 0


def test_nothing_is_due_before_its_interval() -> None:
    first = interview([3], sid="a", day=0)

    plan = build_review_plan([first], now=T0 + timedelta(hours=23))

    assert plan.due == () and len(plan.upcoming) == 1
    assert plan.next_due_at == T0 + timedelta(days=1)


def test_passing_reviews_stretch_the_interval_then_graduate() -> None:
    first = interview([4], sid="a", day=0)
    (q,) = ids(first)
    history = [first]
    day = 0.0
    for streak in range(GRADUATION_STREAK):
        day += INTERVAL_DAYS[streak]
        history.append(interview([8], reviews=(q,), sid=f"r{streak}", day=day))
        plan = build_review_plan(history, now=T0 + timedelta(days=day))
        if streak + 1 < GRADUATION_STREAK:
            (item,) = plan.upcoming
            assert item.streak == streak + 1
            assert item.due_at == T0 + timedelta(days=day + INTERVAL_DAYS[streak + 1])
            assert len(item.attempts) == streak + 2

    assert plan.due == plan.upcoming == () and plan.graduated == 1


def test_a_failed_review_resets_the_streak() -> None:
    first = interview([4], sid="a", day=0)
    (q,) = ids(first)
    passed = interview([8], reviews=(q,), sid="b", day=1)
    failed = interview([5], reviews=(q,), sid="c", day=4)

    plan = build_review_plan(
        [failed, first, passed], now=T0 + timedelta(days=5)
    )  # any input order

    (item,) = plan.due
    assert item.streak == 0 and item.last.session_id == "c"
    assert item.due_at == T0 + timedelta(days=5)


def test_review_questions_are_asked_first_then_adaptive_selection() -> None:
    first = interview([2, 3, 9], sid="a", day=0)
    q1, q2, _ = ids(first)
    service = make_service([5, 5, 5, 5])
    session = service.start_session(
        starting_level="JR",
        max_questions=4,
        review_question_ids=(q2, "no-such-id", q1, q2),
    )

    session, _ = run(service, session, 4)

    asked = [t.question.id for t in session.turns]
    assert asked[:2] == [q2, q1]  # duplicates and unknown ids skipped
    assert len(set(asked)) == 4  # then the usual no-repeat adaptive selection


def test_more_reviews_than_questions_is_rejected() -> None:
    with pytest.raises(InterviewSessionError):
        make_service([]).start_session(max_questions=1, review_question_ids=("a", "b"))


def test_reviews_survive_the_checkpoint_codec_and_old_checkpoints_load() -> None:
    session = make_service([]).start_session(
        max_questions=3, review_question_ids=("x", "y")
    )
    data = session_to_dict(session)

    assert session_from_dict(data) == session
    data.pop("review_question_ids")  # checkpoint written before this feature
    assert session_from_dict(data).review_question_ids == ()
