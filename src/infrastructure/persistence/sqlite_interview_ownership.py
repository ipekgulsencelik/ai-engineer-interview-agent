"""Transactional, file-backed interview ownership mapping."""

from __future__ import annotations

import hmac
import sqlite3
from contextlib import closing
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


class SQLiteInterviewOwnershipRepository:
    """First-writer-wins; never adopt or overwrite an existing owner.

    This store contains pseudonymous subject and tenant identifiers.
    Keep its file under the same access controls and backup policy as the
    checkpoint database. A missing ownership record always denies access.
    """

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        if not str(path).strip() or str(path) == ":memory:":
            raise InterviewOwnershipError("ownership database must be file-backed")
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
                        subject_id TEXT NOT NULL
                    )
                    """
                )
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("ownership store unavailable") from exc

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path, timeout=5.0)
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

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
                        session_id, issuer, tenant_id, subject_id
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        principal.issuer,
                        principal.tenant_id,
                        principal.subject_id,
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
            return False  # Malformed, missing and unowned ids all map to 404.
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        try:
            with closing(self._connect()) as conn:
                row = conn.execute(
                    """
                    SELECT issuer, tenant_id, subject_id
                    FROM interview_owners
                    WHERE session_id = ?
                    """,
                    (session_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise InterviewOwnershipError("ownership lookup failed") from exc
        if row is None:
            return False
        return all(
            hmac.compare_digest(
                actual.encode("utf-8"), expected.encode("utf-8")
            )
            for actual, expected in zip(
                row,
                (principal.issuer, principal.tenant_id, principal.subject_id),
                strict=True,
            )
        )
