"""Retention migration and irreversible ownership tombstone contracts."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.application.security.interview_ownership import VerifiedInterviewPrincipal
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
