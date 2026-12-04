"""Authenticated erasure: deny-by-default, restart and real checkpoint removal."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.config.settings import settings
from src.infrastructure.containers.service_container import ServiceContainer
from tests.api.test_interview_ownership_api import KEY, BASE, auth


def client_on(folder: Path, *, sqlite: bool = False) -> TestClient:
    """sqlite=True pins the SQLite files, for tests that inspect them; else
    the configured store (PostgreSQL when INTERVIEW_TEST_DATABASE_URL is set)."""

    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory="/nonexistent-market-data",
            interview_db_path=folder / "interviews.sqlite",
            interview_auth_enabled=True,
            interview_auth_key=KEY,
            interview_ownership_db_path=folder / "owners.sqlite",
            **({"interview_database_url": ""} if sqlite else {}),
        )

    return TestClient(create_app(container_factory=factory))


def test_only_owner_can_erase_real_checkpoint_history(tmp_path: Path) -> None:
    with client_on(tmp_path, sqlite=True) as client:
        body = client.post(BASE, headers=auth(), json={"max_questions": 3}).json()
        session_id = body["session_id"]
        assert client.post(
            f"{BASE}/{session_id}/answers",
            headers=auth(), json={"answer": "a secret answer"},
        ).status_code == 200
        for headers, expected in (
            ({}, 401),
            (auth(subject="bob"), 404),
            (auth(tenant="different"), 404),
        ):
            assert client.delete(f"{BASE}/{session_id}", headers=headers).status_code == expected
        assert client.get(f"{BASE}/{session_id}", headers=auth()).status_code == 200
        assert client.delete(f"{BASE}/{session_id}", headers=auth()).status_code == 204
        assert client.delete(f"{BASE}/{session_id}", headers=auth()).status_code == 404
        assert client.get(f"{BASE}/{session_id}", headers=auth()).status_code == 404
        assert client.post(
            f"{BASE}/{session_id}/answers", headers=auth(),
            json={"answer": "must be denied"},
        ).status_code == 404
    with sqlite3.connect(tmp_path / "interviews.sqlite") as conn:
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "checkpoints" in tables
        # Saver versions differ: only inspect payload tables that exist.
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            if table not in tables:
                continue
            count = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE thread_id=?", (session_id,)
            ).fetchone()[0]
            assert count == 0, (table, count)
    with sqlite3.connect(tmp_path / "owners.sqlite") as conn:
        assert conn.execute(
            "SELECT count(*) FROM interview_owners WHERE session_id=?",
            (session_id,),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM interview_deleted_sessions WHERE session_id=?",
            (session_id,),
        ).fetchone()[0] == 1

    with client_on(tmp_path, sqlite=True) as restarted:
        assert restarted.get(f"{BASE}/{session_id}", headers=auth()).status_code == 404


def test_legacy_unknown_invalid_session_id_and_demo_deletion(tmp_path: Path) -> None:
    with client_on(tmp_path) as client:
        assert client.delete(
            f"{BASE}/unknown", headers=auth()
        ).status_code == 404
        assert client.delete(
            f"{BASE}/bad%20session", headers=auth()
        ).status_code == 404

    def demo() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            interview_auth_enabled=False,
            interview_db_path=None,
        )

    with TestClient(create_app(container_factory=demo)) as client:
        assert client.delete(f"{BASE}/anything").status_code == 404


def test_failed_checkpoint_erasure_is_denied_then_recovered(tmp_path: Path) -> None:
    with client_on(tmp_path, sqlite=True) as client:
        started = client.post(BASE, headers=auth(), json={"max_questions": 2})
        session_id = started.json()["session_id"]
        container = client.app.state.container
        graph = container.interview_graph
        original_delete = graph.delete

        def broken(_: str) -> None:
            raise OSError("injected I/O failure")

        graph.delete = broken
        assert client.delete(f"{BASE}/{session_id}", headers=auth()).status_code == 503
        assert client.get(f"{BASE}/{session_id}", headers=auth()).status_code == 404
        graph.delete = original_delete
        with container.interview_ownership.operation():
            assert container.interview_deletion.sweep(cutoff=-1).erased == 1
        assert client.get(f"{BASE}/{session_id}", headers=auth()).status_code == 404
    with sqlite3.connect(tmp_path / "owners.sqlite") as conn:
        assert conn.execute(
            "SELECT count(*) FROM interview_owners WHERE session_id=?",
            (session_id,),
        ).fetchone()[0] == 0


def test_failed_finalization_stays_deny_all_until_recovered(tmp_path: Path) -> None:
    with client_on(tmp_path) as client:
        started = client.post(BASE, headers=auth(), json={"max_questions": 2})
        session_id = started.json()["session_id"]
        container = client.app.state.container
        owner = container.interview_ownership
        original_finish = owner.finish_delete

        def broken(*, session_id: str) -> None:
            raise OSError("injected finalization failure")

        owner.finish_delete = broken
        assert client.delete(f"{BASE}/{session_id}", headers=auth()).status_code == 503
        assert client.get(f"{BASE}/{session_id}", headers=auth()).status_code == 404
        owner.finish_delete = original_finish
        with owner.operation():
            assert container.interview_deletion.sweep(cutoff=-1).erased == 1
        assert client.get(f"{BASE}/{session_id}", headers=auth()).status_code == 404



@pytest.mark.parametrize("env", ["production", " PRODUCTION "])
def test_production_owner_can_delete_and_other_users_cannot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    """Production allowlist and verified owner deletion must cooperate."""
    monkeypatch.setattr(settings, "ENV", env)
    with client_on(tmp_path) as client:
        assert client.post(BASE, json={"max_questions": 2}).status_code == 401
        started = client.post(
            BASE, json={"max_questions": 2}, headers=auth()
        )
        assert started.status_code == 201, started.text
        sid = started.json()["session_id"]
        assert client.delete(f"{BASE}/{sid}").status_code == 401
        assert client.delete(
            f"{BASE}/{sid}", headers=auth(subject="other-user")
        ).status_code == 404
        assert client.delete(
            f"{BASE}/{sid}", headers=auth(tenant="another-tenant")
        ).status_code == 404
        assert client.get(f"{BASE}/{sid}", headers=auth()).status_code == 200
        assert client.delete(f"{BASE}/{sid}", headers=auth()).status_code == 204
        assert client.get(f"{BASE}/{sid}", headers=auth()).status_code == 404
        # The delete exception must not expose the unrelated CV API.
        assert client.post("/api/v1/cv/analyze").status_code == 404
