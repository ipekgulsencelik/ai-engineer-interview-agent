"""Transactional, file-backed ownership and deletion tombstones.

All secured API graph operations must use exclusive() around the ownership
check and checkpoint operation. This coarse-grained, cross-process SQLite gate
trades throughput for safety in the current single-node architecture.
"""

from __future__ import annotations

import hmac
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from src.application.security.interview_ownership import (
    InterviewOwnershipError,
    VerifiedInterviewPrincipal,
)


def _validate_session_id(session_id: str) -> None:
    if (
        not isinstance(session_id, str)
        or not 1 <= len(session_id) <= 128
        or not session_id.isascii()
        or not all(char.isalnum() or char in "-_" for char in session_id)
    ):
        raise InterviewOwnershipError("invalid session id")


def _matches(row: tuple[str, str, str], principal: VerifiedInterviewPrincipal) -> bool:
    return all(
        hmac.compare_digest(actual.encode("utf-8"), expected.encode("utf-8"))
        for actual, expected in zip(
            row, (principal.issuer, principal.tenant_id, principal.subject_id),
            strict=True,
        )
    )


class SQLiteInterviewOwnershipRepository:
    """Persistent owner records; deletion permanently reserves a session ID."""

    def __init__(
        self, path: Path | str, *, clock: Callable[[], float] = time.time
    ) -> None:
        if not str(path).strip() or str(path) == ":memory:":
            raise InterviewOwnershipError("ownership database must be file-backed")
        self._path = Path(path)
        self._gate_path = Path(str(self._path) + ".operation-gate.sqlite")
        self._clock = clock
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS interview_owners (
                        session_id TEXT PRIMARY KEY,
                        issuer TEXT NOT NULL,
                        tenant_id TEXT NOT NULL,
                        subject_id TEXT NOT NULL,
                        created_at INTEGER NOT NULL DEFAULT 0,
                        state TEXT NOT NULL DEFAULT 'active',
                        delete_attempts INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(interview_owners)")
                }
                if "created_at" not in columns:
                    conn.execute(
                        "ALTER TABLE interview_owners ADD COLUMN created_at "
                        "INTEGER NOT NULL DEFAULT 0"
                    )
                if "state" not in columns:
                    conn.execute(
                        "ALTER TABLE interview_owners ADD COLUMN state "
                        "TEXT NOT NULL DEFAULT 'active'"
                    )
                if "delete_attempts" not in columns:
                    conn.execute(
                        "ALTER TABLE interview_owners ADD COLUMN delete_attempts "
                        "INTEGER NOT NULL DEFAULT 0"
                    )
                # Legacy rows get a new retention baseline on first migration.
                conn.execute(
                    "UPDATE interview_owners SET created_at=? WHERE created_at=0",
                    (int(self._clock()),),
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS interview_deleted_sessions (
                        session_id TEXT PRIMARY KEY
                    )
                    """
                )
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("ownership store unavailable") from exc

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path, timeout=30.0)
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Global cross-process gate: no authorized graph work races deletion.

        All API session reads, starts, answers and deletion must take this lock.
        Do not use direct graph access from other applications or replicas.
        """
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(self._gate_path, timeout=120.0)
            conn.execute("PRAGMA busy_timeout=120000")
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            if conn is not None:
                conn.close()
            raise InterviewOwnershipError("interview operation lock unavailable") from exc
        try:
            yield
        finally:
            conn.rollback()
            conn.close()

    def bind(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool:
        _validate_session_id(session_id)
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO interview_owners (
                        session_id, issuer, tenant_id, subject_id, created_at, state
                    )
                    SELECT ?, ?, ?, ?, ?, 'active'
                    WHERE NOT EXISTS (
                        SELECT 1 FROM interview_deleted_sessions WHERE session_id=?
                    )
                    """,
                    (
                        session_id, principal.issuer, principal.tenant_id,
                        principal.subject_id, int(self._clock()), session_id,
                    ),
                )
                return cursor.rowcount == 1
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("ownership binding failed") from exc

    def is_owner(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool:
        try:
            _validate_session_id(session_id)
        except InterviewOwnershipError:
            return False
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        try:
            with closing(self._connect()) as conn:
                row = conn.execute(
                    """
                    SELECT issuer, tenant_id, subject_id FROM interview_owners
                    WHERE session_id=? AND state='active'
                    """,
                    (session_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("ownership lookup failed") from exc
        return row is not None and _matches(row, principal)

    def active_sessions(
        self, *, principal: VerifiedInterviewPrincipal, limit: int
    ) -> tuple[tuple[str, int], ...]:
        """The principal's active (not deleting/deleted) interviews, newest first."""
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        if not isinstance(limit, int) or not 1 <= limit <= 500:
            raise InterviewOwnershipError("invalid limit")
        try:
            with closing(self._connect()) as conn:
                rows = conn.execute(
                    """
                    SELECT session_id, issuer, tenant_id, subject_id, created_at
                    FROM interview_owners
                    WHERE issuer=? AND tenant_id=? AND subject_id=? AND state='active'
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (principal.issuer, principal.tenant_id, principal.subject_id, limit),
                ).fetchall()
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("ownership listing failed") from exc
        # Same exact-match rule as is_owner(), applied to every returned row.
        return tuple(
            (row[0], int(row[4])) for row in rows if _matches(row[1:4], principal)
        )

    def begin_delete(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool:
        try:
            _validate_session_id(session_id)
        except InterviewOwnershipError:
            return False
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    """
                    SELECT issuer, tenant_id, subject_id FROM interview_owners
                    WHERE session_id=? AND state='active'
                    """,
                    (session_id,),
                ).fetchone()
                if row is None or not _matches(row, principal):
                    return False
                return conn.execute(
                    "UPDATE interview_owners SET state='deleting' "
                    "WHERE session_id=? AND state='active'",
                    (session_id,),
                ).rowcount == 1
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("cannot mark interview for erasure") from exc

    def pending_deletions(self, *, limit: int) -> tuple[str, ...]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        try:
            with closing(self._connect()) as conn:
                return tuple(
                    row[0] for row in conn.execute(
                        """
                        SELECT session_id FROM interview_owners
                        WHERE state='deleting'
                        ORDER BY delete_attempts, created_at, session_id LIMIT ?
                        """,
                        (limit,),
                    )
                )
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("pending erasures unavailable") from exc

    def mark_expired_before(self, *, cutoff: int, limit: int) -> int:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                ids = [
                    row[0] for row in conn.execute(
                        """
                        SELECT session_id FROM interview_owners
                        WHERE state='active' AND created_at <= ?
                        ORDER BY created_at, session_id LIMIT ?
                        """,
                        (cutoff, limit),
                    )
                ]
                for session_id in ids:
                    conn.execute(
                        "UPDATE interview_owners SET state='deleting' "
                        "WHERE session_id=? AND state='active'",
                        (session_id,),
                    )
                return len(ids)
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("retention marking failed") from exc

    def record_delete_failure(self, *, session_id: str) -> None:
        _validate_session_id(session_id)
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                cursor = conn.execute(
                    """
                    UPDATE interview_owners
                    SET delete_attempts = delete_attempts + 1
                    WHERE session_id=? AND state='deleting'
                    """,
                    (session_id,),
                )
                if cursor.rowcount != 1:
                    raise InterviewOwnershipError("failed deletion marker missing")
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("cannot record deletion failure") from exc

    def finish_delete(self, *, session_id: str) -> None:
        _validate_session_id(session_id)
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT state FROM interview_owners WHERE session_id=?",
                    (session_id,),
                ).fetchone()
                if row is None or row[0] != "deleting":
                    raise InterviewOwnershipError("session is not marked for deletion")
                conn.execute(
                    "INSERT OR IGNORE INTO interview_deleted_sessions(session_id) VALUES (?)",
                    (session_id,),
                )
                conn.execute(
                    "DELETE FROM interview_owners WHERE session_id=? AND state='deleting'",
                    (session_id,),
                )
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("cannot finalize erasure") from exc
