"""Owner-scoped interview history and progress (Faz 4)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)
from tests.api.test_interview_ownership_api import BASE, KEY, app_on, auth  # noqa: E402

HISTORY = BASE  # GET /interview/sessions
PROGRESS = "/api/v1/interview/progress"
STRONG = (
    "Retrieval of relevant chunks with embeddings grounds generation in context; "
    "trade-offs are latency and cost, and I measure faithfulness on a labelled set."
)


def run_interview(
    client: TestClient,
    headers: dict[str, str],
    *,
    answers: list[str],
    level: str = "MID",
) -> str:
    started = client.post(
        BASE,
        json={"starting_level": level, "max_questions": len(answers)},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    session_id = started.json()["session_id"]
    for answer in answers:
        assert (
            client.post(
                f"{BASE}/{session_id}/answers", json={"answer": answer}, headers=headers
            ).status_code
            == 200
        )
    return session_id


def test_history_lists_only_my_interviews_newest_first(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        first = run_interview(client, auth(subject="alice"), answers=["weak"])
        second = run_interview(client, auth(subject="alice"), answers=[STRONG, STRONG])
        run_interview(client, auth(subject="bob"), answers=["bob's answer"])
        run_interview(
            client, auth(subject="alice", tenant="tenant-b"), answers=["other tenant"]
        )

        body = client.get(HISTORY, headers=auth(subject="alice")).json()

    ids = [item["session_id"] for item in body["interviews"]]
    assert set(ids) == {first, second}
    assert (
        ids.index(second) <= ids.index(first)
        or len({i["started_at"] for i in body["interviews"]}) == 1
    )
    latest = next(i for i in body["interviews"] if i["session_id"] == second)
    assert latest["finished"] is True and latest["answered"] == 2
    assert latest["average_score"] is not None and latest["category_scores"]


def test_unfinished_interviews_are_listed_for_resuming(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        started = client.post(BASE, json={"max_questions": 3}, headers=auth()).json()
        body = client.get(HISTORY, headers=auth()).json()

    (item,) = body["interviews"]
    assert item["session_id"] == started["session_id"]
    assert (
        item["finished"] is False
        and item["answered"] == 0
        and item["average_score"] is None
    )


def test_progress_tracks_categories_across_interviews(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        run_interview(client, auth(), answers=["not sure"] * 8)
        run_interview(client, auth(), answers=[STRONG] * 8)
        run_interview(client, auth(subject="bob"), answers=[STRONG] * 8)

        body = client.get(PROGRESS, headers=auth()).json()

    assert body["sessions_with_answers"] == 2
    by_category = {c["category"]: c for c in body["categories"]}
    assert len(by_category) == 8  # 8 questions rotate through all categories
    rag = by_category["rag"]
    assert len(rag["points"]) == 2
    assert rag["latest_score"] > rag["first_score"] and rag["trend"] == "improving"
    assert len(body["weakest_categories"]) == 3
    assert all(c in by_category for c in body["weakest_categories"])


def test_deleted_interviews_leave_history_and_progress(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        keep = run_interview(client, auth(), answers=[STRONG])
        gone = run_interview(client, auth(), answers=["delete me"])
        assert client.delete(f"{BASE}/{gone}", headers=auth()).status_code == 204

        history = client.get(HISTORY, headers=auth()).json()["interviews"]
        progress = client.get(PROGRESS, headers=auth()).json()

    assert [i["session_id"] for i in history] == [keep]
    assert progress["sessions_with_answers"] == 1


@pytest.mark.parametrize("path", [HISTORY, PROGRESS])
def test_history_requires_a_signed_identity(tmp_path: Path, path: str) -> None:
    with app_on(tmp_path) as client:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=auth(key="wrong-key-" + KEY)).status_code == 401


@pytest.mark.parametrize("path", [HISTORY, PROGRESS])
def test_history_is_not_offered_in_the_unauthenticated_demo(
    tmp_path: Path, path: str
) -> None:
    container = ServiceContainer(
        use_semantic_retrieval=False,
        market_data_directory="/nonexistent-market-data",
        interview_db_path=tmp_path / "interviews.sqlite",
    )
    with TestClient(create_app(container_factory=lambda: container)) as client:
        client.post(BASE, json={"max_questions": 2})  # someone's demo interview
        response = client.get(path)

    assert response.status_code == 404
    assert "sign-in" in response.json()["detail"]
