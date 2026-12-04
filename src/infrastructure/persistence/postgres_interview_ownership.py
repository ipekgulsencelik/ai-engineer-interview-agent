"""PostgreSQL ownership and deletion tombstones (same contract as SQLite).

Drop-in for SQLiteInterviewOwnershipRepository when INTERVIEW_DATABASE_URL
is set, so interviews survive restarts on hosts without a persistent disk
(Cloud Run). Semantics are identical:

- exclusive() is the global gate around every authorized graph operation;
  here a transaction-level advisory lock, so it also holds across processes
  and instances, and behind a transaction-mode connection pooler.
- Row locks (SELECT ... FOR UPDATE) take the place of SQLite's
  BEGIN IMMEDIATE in read-modify-write operations.
- `id` (BIGSERIAL) gives the insertion order that SQLite's rowid gives, for
  interviews created within the same second.

Needs the optional packages in requirements-postgres.txt.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from src.application.security.interview_ownership import (
    InterviewOwnershipError,
    VerifiedInterviewPrincipal,
)
from src.infrastructure.persistence.postgres_pools import register
from src.infrastructure.persistence.sqlite_interview_ownership import (
    _matches,
    _validate_session_id,
)

# Arbitrary constants identifying this application's advisory locks.
_OPERATION_LOCK = 7_314_002_101
_SCHEMA_LOCK = 7_314_002_102

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS interview_owners (
        id BIGSERIAL NOT NULL,
        session_id TEXT PRIMARY KEY,
        issuer TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        created_at BIGINT NOT NULL,
        state TEXT NOT NULL DEFAULT 'active',
        delete_attempts INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS interview_owners_owner_idx
    ON interview_owners (issuer, tenant_id, subject_id, state, created_at DESC, id DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS interview_deleted_sessions (
        session_id TEXT PRIMARY KEY
    )
    """,
)


class PostgresInterviewOwnershipRepository:
    """Persistent owner records; deletion permanently reserves a session ID."""

    def __init__(
        self,
        database_url: str,
        *,
        clock: Callable[[], float] = time.time,
        pool_size: int = 8,
        timeout: float = 120.0,
    ) -> None:
        if not database_url.strip():
            raise InterviewOwnershipError("ownership database URL is required")
        try:
            import psycopg
            from psycopg_pool import ConnectionPool
        except ImportError as exc:  # optional: requirements-postgres.txt
            raise InterviewOwnershipError(
                "PostgreSQL ownership needs requirements-postgres.txt"
            ) from exc
        self._errors: tuple[type[BaseException], ...] = (psycopg.Error,)
        self._clock = clock
        self._timeout = timeout
        # Operations of this process queue here, not on database connections,
        # so at most one connection per process waits for the advisory lock.
        self._local_gate = threading.Lock()
        try:
            self._pool = register(
                ConnectionPool(
                    conninfo=database_url,
                    min_size=1,
                    max_size=pool_size,
                    kwargs={"autocommit": True},
                    open=True,
                )
            )
            # The gate has its own connection: the holder's queries (bind,
            # is_owner, ...) use self._pool, which waiters never occupy.
            self._gate_pool = register(
                ConnectionPool(
                    conninfo=database_url,
                    min_size=0,
                    max_size=1,
                    kwargs={"autocommit": True},
                    open=True,
                )
            )
            with self._pool.connection() as conn, conn.transaction():
                # Concurrent first starts must not race on CREATE TABLE.
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))
                for statement in _SCHEMA:
                    conn.execute(statement)
        except self._errors as exc:
            raise InterviewOwnershipError("ownership store unavailable") from exc

    def close(self) -> None:
        self._gate_pool.close()
        self._pool.close()

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Global gate: no authorized graph work races deletion, across
        processes and instances.

        In this process, operations first queue on a thread lock, so waiting
        never occupies database connections that the holder needs for its own
        queries. The holder then takes the gate's dedicated connection and a
        transaction-level advisory lock held by an open transaction: it stays
        on one server connection even behind a transaction-mode pooler
        (Neon's pooled endpoint, PgBouncer), where a session-level lock could
        be released on a different connection. Commit or rollback releases
        it, also when the operation fails. The lock is not reentrant.
        """
        if not self._local_gate.acquire(timeout=self._timeout):
            raise InterviewOwnershipError("interview operation lock unavailable")
        try:
            try:
                with (
                    self._gate_pool.connection(timeout=self._timeout) as conn,
                    conn.transaction(),
                ):
                    conn.execute("SET LOCAL lock_timeout = '120s'")
                    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_OPERATION_LOCK,))
                    yield
            except self._errors as exc:
                raise InterviewOwnershipError("interview operation lock unavailable") from exc
            except Exception as exc:  # noqa: BLE001 - pool timeout
                if type(exc).__name__ == "PoolTimeout":
                    raise InterviewOwnershipError("interview operation lock unavailable") from exc
                raise
        finally:
            self._local_gate.release()

    def bind(self, *, session_id: str, principal: VerifiedInterviewPrincipal) -> bool:
        _validate_session_id(session_id)
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        try:
            with self._pool.connection() as conn, conn.transaction():
                cursor = conn.execute(
                    """
                    INSERT INTO interview_owners (
                        session_id, issuer, tenant_id, subject_id, created_at, state
                    )
                    SELECT %s, %s, %s, %s, %s, 'active'
                    WHERE NOT EXISTS (
                        SELECT 1 FROM interview_deleted_sessions WHERE session_id = %s
                    )
                    ON CONFLICT (session_id) DO NOTHING
                    """,
                    (
                        session_id, principal.issuer, principal.tenant_id,
                        principal.subject_id, int(self._clock()), session_id,
                    ),
                )
                return cursor.rowcount == 1
        except self._errors as exc:
            raise InterviewOwnershipError("ownership binding failed") from exc

    def is_owner(self, *, session_id: str, principal: VerifiedInterviewPrincipal) -> bool:
        try:
            _validate_session_id(session_id)
        except InterviewOwnershipError:
            return False
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        try:
            with self._pool.connection() as conn:
                row = conn.execute(
                    """
                    SELECT issuer, tenant_id, subject_id FROM interview_owners
                    WHERE session_id = %s AND state = 'active'
                    """,
                    (session_id,),
                ).fetchone()
        except self._errors as exc:
            raise InterviewOwnershipError("ownership lookup failed") from exc
        return row is not None and _matches(tuple(row), principal)

    def active_sessions(
        self, *, principal: VerifiedInterviewPrincipal, limit: int
    ) -> tuple[tuple[str, int], ...]:
        """The principal's active (not deleting/deleted) interviews, newest first."""
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        if not isinstance(limit, int) or not 1 <= limit <= 500:
            raise InterviewOwnershipError("invalid limit")
        try:
            with self._pool.connection() as conn:
                rows = conn.execute(
                    """
                    SELECT session_id, issuer, tenant_id, subject_id, created_at
                    FROM interview_owners
                    WHERE issuer = %s AND tenant_id = %s AND subject_id = %s
                      AND state = 'active'
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (principal.issuer, principal.tenant_id, principal.subject_id, limit),
                ).fetchall()
        except self._errors as exc:
            raise InterviewOwnershipError("ownership listing failed") from exc
        return tuple(
            (row[0], int(row[4])) for row in rows if _matches(tuple(row[1:4]), principal)
        )

    def begin_delete(self, *, session_id: str, principal: VerifiedInterviewPrincipal) -> bool:
        try:
            _validate_session_id(session_id)
        except InterviewOwnershipError:
            return False
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise InterviewOwnershipError("invalid principal")
        try:
            with self._pool.connection() as conn, conn.transaction():
                row = conn.execute(
                    """
                    SELECT issuer, tenant_id, subject_id FROM interview_owners
                    WHERE session_id = %s AND state = 'active'
                    FOR UPDATE
                    """,
                    (session_id,),
                ).fetchone()
                if row is None or not _matches(tuple(row), principal):
                    return False
                return conn.execute(
                    "UPDATE interview_owners SET state = 'deleting' "
                    "WHERE session_id = %s AND state = 'active'",
                    (session_id,),
                ).rowcount == 1
        except self._errors as exc:
            raise InterviewOwnershipError("cannot mark interview for erasure") from exc

    def pending_deletions(self, *, limit: int) -> tuple[str, ...]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        try:
            with self._pool.connection() as conn:
                rows = conn.execute(
                    """
                    SELECT session_id FROM interview_owners
                    WHERE state = 'deleting'
                    ORDER BY delete_attempts, created_at, session_id LIMIT %s
                    """,
                    (limit,),
                ).fetchall()
        except self._errors as exc:
            raise InterviewOwnershipError("pending erasures unavailable") from exc
        return tuple(row[0] for row in rows)

    def mark_expired_before(self, *, cutoff: int, limit: int) -> int:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        try:
            with self._pool.connection() as conn, conn.transaction():
                return conn.execute(
                    """
                    UPDATE interview_owners SET state = 'deleting'
                    WHERE session_id IN (
                        SELECT session_id FROM interview_owners
                        WHERE state = 'active' AND created_at <= %s
                        ORDER BY created_at, session_id
                        LIMIT %s
                        FOR UPDATE
                    )
                    """,
                    (cutoff, limit),
                ).rowcount
        except self._errors as exc:
            raise InterviewOwnershipError("retention marking failed") from exc

    def record_delete_failure(self, *, session_id: str) -> None:
        _validate_session_id(session_id)
        try:
            with self._pool.connection() as conn, conn.transaction():
                cursor = conn.execute(
                    """
                    UPDATE interview_owners
                    SET delete_attempts = delete_attempts + 1
                    WHERE session_id = %s AND state = 'deleting'
                    """,
                    (session_id,),
                )
                if cursor.rowcount != 1:
                    raise InterviewOwnershipError("failed deletion marker missing")
        except self._errors as exc:
            raise InterviewOwnershipError("cannot record deletion failure") from exc

    def finish_delete(self, *, session_id: str) -> None:
        _validate_session_id(session_id)
        try:
            with self._pool.connection() as conn, conn.transaction():
                row = conn.execute(
                    "SELECT state FROM interview_owners WHERE session_id = %s FOR UPDATE",
                    (session_id,),
                ).fetchone()
                if row is None or row[0] != "deleting":
                    raise InterviewOwnershipError("session is not marked for deletion")
                conn.execute(
                    "INSERT INTO interview_deleted_sessions (session_id) VALUES (%s) "
                    "ON CONFLICT (session_id) DO NOTHING",
                    (session_id,),
                )
                conn.execute(
                    "DELETE FROM interview_owners WHERE session_id = %s AND state = 'deleting'",
                    (session_id,),
                )
        except self._errors as exc:
            raise InterviewOwnershipError("cannot finalize erasure") from exc
