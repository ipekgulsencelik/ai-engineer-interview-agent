"""Spaced repetition of weak interview questions (Faz 4).

"Two weeks ago you scored 4/10 on this question; let's try it again."

A Leitner-style schedule over the questions a user has answered:

- A question enters the review deck the first time it scores below
  PASS_SCORE.
- After each attempt the next review is due after INTERVAL_DAYS[streak]
  days, where streak is the number of consecutive passing attempts at the
  end of its history. A failed attempt resets the streak, so the question
  comes back the next day.
- After GRADUATION_STREAK consecutive passes the question leaves the deck.

Pure functions over sessions the caller has already authorized and loaded,
like interview_progress; no storage and no clock access here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.application.services.interview_progress import OwnedSession

PASS_SCORE = 7.0
# Days until the next review, by the number of consecutive passes so far.
INTERVAL_DAYS = (1, 3, 7)
GRADUATION_STREAK = len(INTERVAL_DAYS)


@dataclass(frozen=True, slots=True)
class Attempt:
    session_id: str
    answered_at: datetime
    score: float


@dataclass(frozen=True, slots=True)
class ReviewItem:
    question_id: str
    category: str
    question: str
    attempts: tuple[Attempt, ...]
    streak: int
    due_at: datetime

    @property
    def last(self) -> Attempt:
        return self.attempts[-1]

    def is_due(self, now: datetime) -> bool:
        return self.due_at <= now


@dataclass(frozen=True, slots=True)
class ReviewPlan:
    due: tuple[ReviewItem, ...]
    upcoming: tuple[ReviewItem, ...]
    graduated: int

    @property
    def next_due_at(self) -> datetime | None:
        return self.upcoming[0].due_at if self.upcoming else None


def _streak(attempts: Sequence[Attempt]) -> int:
    streak = 0
    for attempt in reversed(attempts):
        if attempt.score < PASS_SCORE:
            break
        streak += 1
    return streak


def build_review_plan(sessions: Sequence[OwnedSession], *, now: datetime) -> ReviewPlan:
    """Due and upcoming reviews for one user's sessions.

    Sessions are ordered by started_at; ties keep input order, so pass them
    oldest first (as build_progress expects). Due items come lowest last
    score first, then longest overdue; upcoming items soonest first.
    """
    ordered = sorted(sessions, key=lambda o: o.started_at)  # stable
    attempts: dict[str, list[Attempt]] = {}
    latest_question: dict[str, tuple[str, str]] = {}
    for owned in ordered:
        for turn in owned.session.turns:
            question = turn.question
            attempts.setdefault(question.id, []).append(
                Attempt(
                    session_id=owned.session_id,
                    answered_at=owned.started_at,
                    score=float(turn.evaluation.score),
                )
            )
            latest_question[question.id] = (str(question.category), question.text)

    items: list[ReviewItem] = []
    graduated = 0
    for question_id, history in attempts.items():
        first_miss = next(
            (i for i, a in enumerate(history) if a.score < PASS_SCORE), None
        )
        if first_miss is None:
            continue  # never weak: not in the deck
        streak = _streak(history)
        if streak >= GRADUATION_STREAK:
            graduated += 1
            continue
        category, text = latest_question[question_id]
        items.append(
            ReviewItem(
                question_id=question_id,
                category=category,
                question=text,
                attempts=tuple(history[first_miss:]),
                streak=streak,
                due_at=history[-1].answered_at + timedelta(days=INTERVAL_DAYS[streak]),
            )
        )

    due = sorted(
        (i for i in items if i.is_due(now)),
        key=lambda i: (i.last.score, i.due_at, i.question_id),
    )
    upcoming = sorted(
        (i for i in items if not i.is_due(now)),
        key=lambda i: (i.due_at, i.question_id),
    )
    return ReviewPlan(due=tuple(due), upcoming=tuple(upcoming), graduated=graduated)
