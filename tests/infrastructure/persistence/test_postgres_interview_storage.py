"""PostgreSQL interview storage (INTERVIEW_DATABASE_URL).

Runs only with INTERVIEW_TEST_DATABASE_URL (CI's PostgreSQL service, or a
local container); tests/conftest.py gives each test its own schema. The API
suites also run against PostgreSQL in that mode; these tests check what the
API cannot see: the rows, the lock and the ownership contract directly.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from tests.conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="set INTERVIEW_TEST_DATABASE_URL to run PostgreSQL tests"
)


def database_url() -> str:
    from src.config.settings import settings

    return settings.INTERVIEW_DATABASE_URL.get_secret_value()  # the per-test schema


def principal(subject: str = "alice"):
    from src.application.security.interview_ownership import VerifiedInterviewPrincipal

    return VerifiedInterviewPrincipal(issuer="iss", tenant_id="t", subject_id=subject)


def repo(clock: float = 1000.0):
    from src.infrastructure.persistence.postgres_interview_ownership import (
        PostgresInterviewOwnershipRepository,
    )

    return PostgresInterviewOwnershipRepository(database_url(), clock=lambda: clock)


def test_ownership_contract_matches_sqlite() -> None:
    owners = repo()
    alice, bob = principal("alice"), principal("bob")

    assert owners.bind(session_id="s1", principal=alice)
    assert not owners.bind(session_id="s1", principal=bob)  # first owner wins
    assert owners.is_owner(session_id="s1", principal=alice)
    assert not owners.is_owner(session_id="s1", principal=bob)
    assert not owners.is_owner(session_id="bad id!", principal=alice)

    assert not owners.begin_delete(session_id="s1", principal=bob)
    assert owners.begin_delete(session_id="s1", principal=alice)
    assert owners.pending_deletions(limit=10) == ("s1",)
    owners.record_delete_failure(session_id="s1")
    owners.finish_delete(session_id="s1")

    # A deleted id stays reserved: it can never be bound again.
    assert not owners.bind(session_id="s1", principal=alice)
    assert owners.pending_deletions(limit=10) == ()


def test_same_second_interviews_keep_insertion_order() -> None:
    owners = repo(clock=5000.0)  # all created in the same second
    for session_id in ("first", "second", "third"):
        owners.bind(session_id=session_id, principal=principal())

    listed = [sid for sid, _ in owners.active_sessions(principal=principal(), limit=10)]

    assert listed == ["third", "second", "first"]  # newest first, ties by insertion


def test_retention_marks_only_expired_active_interviews() -> None:
    repo(clock=100.0).bind(session_id="old", principal=principal())
    repo(clock=900.0).bind(session_id="fresh", principal=principal())

    marked = repo().mark_expired_before(cutoff=500, limit=10)

    assert marked == 1 and repo().pending_deletions(limit=10) == ("old",)
    assert [sid for sid, _ in repo().active_sessions(principal=principal(), limit=10)] == ["fresh"]


def test_advisory_lock_serializes_independent_repositories() -> None:
    first, second = repo(), repo()
    entered, release, acquired = threading.Event(), threading.Event(), threading.Event()
    errors: list[Exception] = []

    def hold() -> None:
        try:
            with first.exclusive():
                entered.set()
                assert release.wait(timeout=10)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def attempt() -> None:
        try:
            assert entered.wait(timeout=10)
            with second.exclusive():
                acquired.set()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    a, b = threading.Thread(target=hold), threading.Thread(target=attempt)
    a.start()
    assert entered.wait(timeout=10)
    b.start()
    try:
        assert not acquired.wait(timeout=0.3)  # blocked while the first holds it
    finally:
        release.set()
        a.join(timeout=10)
        b.join(timeout=10)
    assert not errors and acquired.is_set()


def test_erasure_deletes_the_checkpoint_rows(tmp_path: Path) -> None:
    import psycopg
    from fastapi.testclient import TestClient

    from src.api.app import create_app
    from src.infrastructure.containers.service_container import ServiceContainer
    from tests.api.test_interview_ownership_api import BASE, KEY, auth

    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory="/nonexistent-market-data",
            interview_auth_enabled=True,
            interview_auth_key=KEY,
        )

    def rows(session_id: str) -> int:
        with psycopg.connect(database_url()) as conn:
            return sum(
                conn.execute(f"SELECT count(*) FROM {table} WHERE thread_id = %s", (session_id,)).fetchone()[0]
                for table in ("checkpoints", "checkpoint_writes", "checkpoint_blobs")
            )

    with TestClient(create_app(container_factory=factory)) as client:
        session_id = client.post(BASE, json={"max_questions": 2}, headers=auth()).json()["session_id"]
        client.post(f"{BASE}/{session_id}/answers", json={"answer": "an answer"}, headers=auth())
        before = rows(session_id)
        assert client.delete(f"{BASE}/{session_id}", headers=auth()).status_code == 204

    assert before > 0 and rows(session_id) == 0
    with psycopg.connect(database_url()) as conn:
        assert conn.execute(
            "SELECT count(*) FROM interview_deleted_sessions WHERE session_id = %s", (session_id,)
        ).fetchone()[0] == 1


def test_interviews_survive_an_api_restart() -> None:
    from fastapi.testclient import TestClient

    from src.api.app import create_app
    from src.infrastructure.containers.service_container import ServiceContainer
    from tests.api.test_interview_ownership_api import BASE, KEY, auth

    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory="/nonexistent-market-data",
            interview_db_path=None,  # no SQLite at all
            interview_auth_enabled=True,
            interview_auth_key=KEY,
        )

    with TestClient(create_app(container_factory=factory)) as first:
        started = first.post(BASE, json={"max_questions": 3}, headers=auth()).json()
        first.post(f"{BASE}/{started['session_id']}/answers", json={"answer": "x"}, headers=auth())
    with TestClient(create_app(container_factory=factory)) as restarted:
        resumed = restarted.get(f"{BASE}/{started['session_id']}", headers=auth()).json()
        history = restarted.get(BASE, headers=auth()).json()["interviews"]

    assert resumed["progress"]["answered"] == 1
    assert [item["session_id"] for item in history] == [started["session_id"]]


def test_checkpointer_is_set_up_before_any_operation_gate() -> None:
    """The checkpointer's setup runs CREATE INDEX CONCURRENTLY, which waits for
    every open transaction; a gate holds one. Setting it up inside a gate
    deadlocked (deletion sweep on a fresh process), so the ownership store,
    the only source of gates, must come after it."""
    from src.infrastructure.containers.service_container import ServiceContainer

    container = ServiceContainer(
        use_semantic_retrieval=False,
        market_data_directory="/nonexistent-market-data",
        interview_auth_enabled=True,
        interview_auth_key="test-only-32-byte-interview-authentication-key-not-for-production",
    )
    assert "interview_graph" not in container.__dict__

    _ = container.interview_ownership  # the only source of operation gates

    assert "interview_graph" in container.__dict__  # already set up
    # The sweep takes the gate and erases through the graph (which used to
    # be created, and set up, inside it).
    assert container.interview_deletion.sweep(cutoff=-1).erased == 0
    container.close()


def test_concurrent_gated_operations_do_not_starve_the_holder() -> None:
    """Waiting operations must not take the connections the gate holder
    needs: with one shared pool, pool_size concurrent operations (holder plus
    waiters) left the holder unable to run bind() inside the gate."""
    from src.infrastructure.persistence.postgres_interview_ownership import (
        PostgresInterviewOwnershipRepository,
    )

    owners = PostgresInterviewOwnershipRepository(database_url(), pool_size=2, timeout=5.0)
    errors: list[Exception] = []

    def operation(index: int) -> None:
        try:
            with owners.exclusive():  # as start_interview does
                assert owners.bind(session_id=f"s{index}", principal=principal())
                assert owners.is_owner(session_id=f"s{index}", principal=principal())
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=operation, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    assert len(owners.active_sessions(principal=principal(), limit=50)) == 8
