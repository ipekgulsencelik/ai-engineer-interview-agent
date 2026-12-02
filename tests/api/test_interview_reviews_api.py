"""Spaced repetition API: due reviews and review interviews (Faz 4)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

import src.api.routes.interview_routes as routes  # noqa: E402
from src.api.app import create_app  # noqa: E402
from src.infrastructure.containers.service_container import ServiceContainer  # noqa: E402
from tests.api.test_interview_history_api import STRONG, run_interview  # noqa: E402
from tests.api.test_interview_ownership_api import BASE, app_on, auth  # noqa: E402

REVIEWS = "/api/v1/interview/reviews"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch):
    now = {"t": datetime.now(UTC)}
    monkeypatch.setattr(routes, "_now", lambda: now["t"])

    def advance(days: float) -> None:
        now["t"] += timedelta(days=days)

    return advance


def asked(client: TestClient, session_id: str, headers: dict[str, str]) -> list[dict]:
    return client.get(f"{BASE}/{session_id}", headers=headers).json()["turns"]


def test_weak_answers_become_due_after_a_day(tmp_path: Path, clock) -> None:
    with app_on(tmp_path) as client:
        first = run_interview(client, auth(), answers=["not sure", STRONG, STRONG])
        turns = asked(client, first, auth())

        before = client.get(REVIEWS, headers=auth()).json()
        clock(1.01)
        after = client.get(REVIEWS, headers=auth()).json()

    weak = {t["question"]["id"]: t for t in turns if t["evaluation"]["score"] < 7}
    assert turns[0]["question"]["id"] in weak  # "not sure" always fails
    assert before["due"] == [] and {
        i["question_id"] for i in before["upcoming"]
    } == set(weak)
    assert {i["question_id"] for i in after["due"]} == set(weak)
    scores = [i["last_score"] for i in after["due"]]
    assert scores == sorted(scores)  # lowest score first
    item = next(
        i for i in after["due"] if i["question_id"] == turns[0]["question"]["id"]
    )
    assert (
        item["last_score"] == turns[0]["evaluation"]["score"] and item["attempts"] == 1
    )
    assert item["question"] == turns[0]["question"]["text"]


def test_review_interview_asks_due_questions_first(tmp_path: Path, clock) -> None:
    with app_on(tmp_path) as client:
        first = run_interview(client, auth(), answers=["no idea", "no idea"])
        weak_ids = {t["question"]["id"] for t in asked(client, first, auth())}
        clock(1.01)

        started = client.post(
            BASE, json={"review_due": True, "max_questions": 3}, headers=auth()
        )
        assert started.status_code == 201, started.text
        body = started.json()
        second = run_interview_from(client, body, answers=["no idea"] * 3)
        turns = asked(client, second, auth())
        plan = client.get(REVIEWS, headers=auth()).json()

    assert body["question"]["review"] is True and body["question"]["selection"] is None
    assert {t["question"]["id"] for t in turns[:2]} == weak_ids
    assert (
        len({t["question"]["id"] for t in turns}) == 3
    )  # third one adaptive, no repeat
    # Failed again: streak stays 0. (Due or upcoming depends on the real
    # creation time of the review interview versus the patched clock.)
    reviewed = [
        i for i in (*plan["due"], *plan["upcoming"]) if i["question_id"] in weak_ids
    ]
    assert len(reviewed) == 2
    assert {i["attempts"] for i in reviewed} == {2} and {
        i["streak"] for i in reviewed
    } == {0}


def run_interview_from(client: TestClient, started: dict, *, answers: list[str]) -> str:
    session_id = started["session_id"]
    for answer in answers:
        response = client.post(
            f"{BASE}/{session_id}/answers", json={"answer": answer}, headers=auth()
        )
        assert response.status_code == 200, response.text
    return session_id


def test_reviews_are_per_owner(tmp_path: Path, clock) -> None:
    with app_on(tmp_path) as client:
        run_interview(client, auth(subject="bob"), answers=["no idea"])
        clock(2)
        mine = client.get(REVIEWS, headers=auth()).json()
        nothing_due = client.post(
            BASE, json={"review_due": True, "max_questions": 2}, headers=auth()
        )

    assert mine["due"] == mine["upcoming"] == []
    assert (
        nothing_due.status_code == 409
        and "due for review" in nothing_due.json()["detail"]
    )


def test_reviews_require_a_signed_identity(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        assert client.get(REVIEWS).status_code == 401
        assert client.post(BASE, json={"review_due": True}).status_code == 401


def test_reviews_are_not_offered_in_the_unauthenticated_demo(tmp_path: Path) -> None:
    container = ServiceContainer(
        use_semantic_retrieval=False,
        market_data_directory="/nonexistent-market-data",
        interview_db_path=tmp_path / "interviews.sqlite",
    )
    with TestClient(create_app(container_factory=lambda: container)) as client:
        assert client.get(REVIEWS).status_code == 404
        assert client.post(BASE, json={"review_due": True}).status_code == 404
        # Ordinary demo interviews still work.
        assert client.post(BASE, json={"max_questions": 2}).status_code == 201


def test_review_schedule_is_not_cut_by_the_history_display_limit(
    tmp_path: Path, clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "HISTORY_LIMIT", 1)
    with app_on(tmp_path) as client:
        old = run_interview(client, auth(), answers=["no idea"])
        (old_turn,) = asked(client, old, auth())
        client.post(
            BASE, json={"max_questions": 2}, headers=auth()
        )  # newer, unanswered
        clock(1.01)

        history = client.get(BASE, headers=auth()).json()["interviews"]
        plan = client.get(REVIEWS, headers=auth()).json()
        started = client.post(
            BASE, json={"review_due": True, "max_questions": 1}, headers=auth()
        )

    assert (
        len(history) == 1 and history[0]["session_id"] != old
    )  # display limit applies
    assert [i["question_id"] for i in plan["due"]] == [old_turn["question"]["id"]]
    assert started.status_code == 201
    assert started.json()["question"]["id"] == old_turn["question"]["id"]
