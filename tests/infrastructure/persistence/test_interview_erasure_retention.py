"""Retention migration and irreversible ownership tombstone contracts."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from src.application.security.interview_deletion import InterviewDeletionService
from src.application.security.interview_ownership import (
    InterviewOwnershipService,
    VerifiedInterviewPrincipal,
)
from src.infrastructure.persistence.sqlite_interview_ownership import (
    SQLiteInterviewOwnershipRepository,
)


def principal(name: str = "alice") -> VerifiedInterviewPrincipal:
    return VerifiedInterviewPrincipal(
        issuer="issuer", tenant_id="tenant", subject_id=name
    )


def test_retention_marks_expired_and_preserves_fresh_and_tombstones(tmp_path: Path) -> None:
    path = tmp_path / "owners.sqlite"
    old = SQLiteInterviewOwnershipRepository(path, clock=lambda: 1000)
    assert old.bind(session_id="old", principal=principal())
    fresh = SQLiteInterviewOwnershipRepository(path, clock=lambda: 4000)
    assert fresh.bind(session_id="fresh", principal=principal())
    assert fresh.mark_expired_before(cutoff=2000, limit=100) == 1
    assert not fresh.is_owner(session_id="old", principal=principal())
    assert fresh.is_owner(session_id="fresh", principal=principal())
    assert fresh.pending_deletions(limit=100) == ("old",)
    fresh.finish_delete(session_id="old")
    assert not fresh.bind(session_id="old", principal=principal("bob"))
    assert fresh.pending_deletions(limit=100) == ()


def test_old_schema_migrates_without_immediate_expiry(tmp_path: Path) -> None:
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE interview_owners("
            "session_id TEXT PRIMARY KEY, issuer TEXT NOT NULL, "
            "tenant_id TEXT NOT NULL, subject_id TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO interview_owners VALUES(?,?,?,?)",
            ("legacy", "issuer", "tenant", "alice"),
        )
    repo = SQLiteInterviewOwnershipRepository(path, clock=lambda: 123456)
    assert repo.is_owner(session_id="legacy", principal=principal())
    assert repo.mark_expired_before(cutoff=123455, limit=100) == 0
    assert repo.mark_expired_before(cutoff=123456, limit=100) == 1


def test_sqlite_operation_gate_serializes_independent_connections(
    tmp_path: Path,
) -> None:
    """A second API worker cannot enter the graph while deletion holds the gate."""
    path = tmp_path / "owners.sqlite"
    first = SQLiteInterviewOwnershipRepository(path)
    second = SQLiteInterviewOwnershipRepository(path)
    entered = threading.Event()
    release = threading.Event()
    acquired = threading.Event()
    errors: list[Exception] = []

    def hold_gate() -> None:
        try:
            with first.exclusive():
                entered.set()
                assert release.wait(timeout=5)
        except Exception as exc:
            errors.append(exc)

    def attempt_gate() -> None:
        try:
            assert entered.wait(timeout=5)
            with second.exclusive():
                acquired.set()
        except Exception as exc:
            errors.append(exc)

    worker_a = threading.Thread(target=hold_gate)
    worker_b = threading.Thread(target=attempt_gate)
    worker_a.start()
    assert entered.wait(timeout=5)
    worker_b.start()
    try:
        assert not acquired.wait(timeout=0.1)
    finally:
        release.set()
        worker_a.join(timeout=5)
        worker_b.join(timeout=5)
    assert not worker_a.is_alive()
    assert not worker_b.is_alive()
    assert not errors
    assert acquired.is_set()


def test_failed_oldest_erasure_does_not_starve_retention_batch(
    tmp_path: Path,
) -> None:
    """Regression: one failed oldest thread must not block healthy later ones."""
    path = tmp_path / "owners.sqlite"
    old = SQLiteInterviewOwnershipRepository(path, clock=lambda: 100)
    assert old.bind(session_id="old", principal=principal())
    assert old.begin_delete(session_id="old", principal=principal())
    middle = SQLiteInterviewOwnershipRepository(path, clock=lambda: 200)
    assert middle.bind(session_id="middle", principal=principal())
    fresh = SQLiteInterviewOwnershipRepository(path, clock=lambda: 300)
    assert fresh.bind(session_id="fresh", principal=principal())

    class SelectiveCheckpointDeleter:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def delete(self, session_id: str) -> None:
            if session_id == "old":
                raise OSError("permanently failing checkpoint")
            self.deleted.append(session_id)

    checkpoints = SelectiveCheckpointDeleter()
    service = InterviewDeletionService(
        owners=InterviewOwnershipService(fresh), checkpoints=checkpoints
    )

    with fresh.exclusive():
        first = service.sweep(cutoff=1000, limit=2)
        second = service.sweep(cutoff=1000, limit=2)
    assert first.marked == 2
    assert first.erased == 1 and first.failed == 1
    assert second.erased == 1 and second.failed == 1
    assert checkpoints.deleted == ["middle", "fresh"]
    assert fresh.pending_deletions(limit=10) == ("old",)
    assert not fresh.is_owner(session_id="old", principal=principal())
    assert not fresh.is_owner(session_id="middle", principal=principal())
    assert not fresh.is_owner(session_id="fresh", principal=principal())
