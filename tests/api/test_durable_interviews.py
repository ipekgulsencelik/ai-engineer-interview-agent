"""Interviews persist in SQLite: they survive an API restart and can be resumed."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("langgraph.checkpoint.sqlite")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)

BASE = "/api/v1/interview/sessions"


def app_on(db: Path, *, sqlite: bool = False) -> TestClient:
    """A fresh app instance; a new instance on the same store = an API restart.

    sqlite=True pins the SQLite file (for tests that inspect it); otherwise
    the configured store, PostgreSQL when INTERVIEW_TEST_DATABASE_URL is set.
    """
    return TestClient(
        create_app(
            container_factory=lambda: ServiceContainer(
                use_semantic_retrieval=False,
                market_data_directory="/nonexistent-market-data",
                interview_db_path=db,
                **({"interview_database_url": ""} if sqlite else {}),
            )
        )
    )


def test_interview_survives_a_restart(tmp_path: Path) -> None:
    db = tmp_path / "interviews.sqlite"

    with app_on(db) as first:
        started = first.post(BASE, json={"starting_level": "MID", "max_questions": 3}).json()
        session_id = started["session_id"]
        first.post(f"{BASE}/{session_id}/answers", json={"answer": "first answer"})

    with app_on(db) as restarted:
        summary = restarted.get(f"{BASE}/{session_id}").json()
        assert summary["progress"]["answered"] == 1
        assert summary["turns"][0]["answer"] == "first answer"
        pending = summary["current_question"]
        assert pending is not None and pending["id"] != started["question"]["id"]

        answered = restarted.post(f"{BASE}/{session_id}/answers", json={"answer": "second"})
        assert answered.status_code == 200
        assert answered.json()["progress"]["answered"] == 2


def test_resume_returns_the_same_pending_question(tmp_path: Path) -> None:
    """A browser refresh must show the question already asked, not a new one."""
    db = tmp_path / "interviews.sqlite"
    with app_on(db) as client:
        started = client.post(BASE, json={"max_questions": 3}).json()
        first = client.get(f"{BASE}/{started['session_id']}").json()["current_question"]
        second = client.get(f"{BASE}/{started['session_id']}").json()["current_question"]

    assert first["id"] == second["id"] == started["question"]["id"]
    assert first["selection"] is not None


def test_finished_interview_has_no_current_question(tmp_path: Path) -> None:
    db = tmp_path / "interviews.sqlite"
    with app_on(db) as client:
        session_id = client.post(BASE, json={"max_questions": 1}).json()["session_id"]
        client.post(f"{BASE}/{session_id}/answers", json={"answer": "only answer"})
        summary = client.get(f"{BASE}/{session_id}").json()

    assert summary["progress"]["finished"] is True
    assert summary["current_question"] is None


def test_database_file_is_created_with_wal(tmp_path: Path) -> None:
    import sqlite3

    db = tmp_path / "nested" / "interviews.sqlite"
    with app_on(db, sqlite=True) as client:
        client.post(BASE, json={"max_questions": 2})

    assert db.exists()
    mode = sqlite3.connect(db).execute("PRAGMA journal_mode").fetchone()[0]
    assert mode == "wal"
