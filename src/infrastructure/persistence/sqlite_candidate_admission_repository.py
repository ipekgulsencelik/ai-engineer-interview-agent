"""SQLite-backed cross-process admission for candidate API processing.

Admission and rate counters share a BEGIN IMMEDIATE transaction to prevent
different API workers from oversubscribing the same tenant or principal.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from src.application.security.candidate_admission import (
    CandidateAdmissionExceeded,
    CandidateAdmissionLease,
    CandidateAdmissionPolicy,
    CandidateAdmissionUnavailable,
    CandidateOperation,
)
from src.application.security.interview_ownership import VerifiedInterviewPrincipal


def _identity_hash(parts: tuple[str, ...]) -> str:
    encoded = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class SQLiteCandidateAdmissionRepository:
    """Atomic quotas; stores opaque identity hashes rather than bearer tokens."""

    def __init__(
        self, path: Path | str, *, clock: Callable[[], float] = time.time
    ) -> None:
        if not str(path).strip() or str(path) == ":memory:":
            raise CandidateAdmissionUnavailable("Admission database must be file-backed")
        self._path = Path(path)
        self._clock = clock
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self._path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            with closing(self._connect()) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                with conn:
                    conn.executescript(
                        """
                        CREATE TABLE IF NOT EXISTS candidate_admission_attempts (
                            lease_id TEXT PRIMARY KEY,
                            operation TEXT NOT NULL,
                            owner_key TEXT NOT NULL,
                            tenant_key TEXT NOT NULL,
                            admitted_at INTEGER NOT NULL
                        );
                        CREATE TABLE IF NOT EXISTS candidate_admission_leases (
                            lease_id TEXT PRIMARY KEY,
                            operation TEXT NOT NULL,
                            owner_key TEXT NOT NULL,
                            tenant_key TEXT NOT NULL,
                            expires_at INTEGER NOT NULL
                        );
                        CREATE INDEX IF NOT EXISTS candidate_attempts_owner
                          ON candidate_admission_attempts (
                            operation, owner_key, admitted_at
                        );
                        CREATE INDEX IF NOT EXISTS candidate_attempts_tenant
                          ON candidate_admission_attempts (
                            operation, tenant_key, admitted_at
                        );
                        CREATE INDEX IF NOT EXISTS candidate_leases_owner
                          ON candidate_admission_leases (
                            operation, owner_key, expires_at
                        );
                        CREATE INDEX IF NOT EXISTS candidate_leases_tenant
                          ON candidate_admission_leases (
                            operation, tenant_key, expires_at
                        );
                        """
                    )
        except (OSError, sqlite3.Error) as exc:
            raise CandidateAdmissionUnavailable("Admission storage unavailable") from exc

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    @staticmethod
    def _count(
        conn: sqlite3.Connection,
        *,
        table: str,
        column: str,
        operation: str,
        key: str,
        timestamp_column: str,
        cutoff: int,
    ) -> int:
        # All identifier arguments originate from fixed internal literals.
        row = conn.execute(
            f"SELECT COUNT(*) FROM {table} "
            f"WHERE operation = ? AND {column} = ? AND {timestamp_column} > ?",
            (operation, key, cutoff),
        ).fetchone()
        if row is None:
            raise CandidateAdmissionUnavailable("Admission counter unavailable")
        return int(row[0])

    @staticmethod
    def _enforce_rate(
        conn: sqlite3.Connection,
        *,
        operation: str,
        column: str,
        key: str,
        limit: int,
        cutoff: int,
        now: int,
        window: int,
    ) -> None:
        if SQLiteCandidateAdmissionRepository._count(
            conn,
            table="candidate_admission_attempts",
            column=column,
            operation=operation,
            key=key,
            timestamp_column="admitted_at",
            cutoff=cutoff,
        ) >= limit:
            row = conn.execute(
                "SELECT MIN(admitted_at) FROM candidate_admission_attempts "
                f"WHERE operation = ? AND {column} = ? AND admitted_at > ?",
                (operation, key, cutoff),
            ).fetchone()
            first = int(row[0]) if row and row[0] is not None else now
            raise CandidateAdmissionExceeded(first + window - now)

    @staticmethod
    def _enforce_inflight(
        conn: sqlite3.Connection,
        *,
        operation: str,
        column: str,
        key: str,
        limit: int,
        now: int,
    ) -> None:
        if SQLiteCandidateAdmissionRepository._count(
            conn,
            table="candidate_admission_leases",
            column=column,
            operation=operation,
            key=key,
            timestamp_column="expires_at",
            cutoff=now,
        ) >= limit:
            raise CandidateAdmissionExceeded(1)

    def acquire(
        self,
        *,
        principal: VerifiedInterviewPrincipal,
        operation: CandidateOperation,
        policy: CandidateAdmissionPolicy,
    ) -> CandidateAdmissionLease:
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise CandidateAdmissionUnavailable("Verified identity required")
        if not isinstance(operation, CandidateOperation):
            raise CandidateAdmissionUnavailable("Invalid operation")
        now = int(self._clock())
        owner = _identity_hash(
            (principal.issuer, principal.tenant_id, principal.subject_id)
        )
        tenant = _identity_hash((principal.issuer, principal.tenant_id))
        lease_id = secrets.token_urlsafe(24)
        cutoff = now - policy.window_seconds
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "DELETE FROM candidate_admission_leases WHERE expires_at <= ?",
                    (now,),
                )
                conn.execute(
                    "DELETE FROM candidate_admission_attempts "
                    "WHERE operation = ? AND admitted_at <= ?",
                    (operation.value, cutoff),
                )
                for column, key, rate, inflight in (
                    ("owner_key", owner, policy.user_per_window, policy.user_inflight),
                    (
                        "tenant_key",
                        tenant,
                        policy.tenant_per_window,
                        policy.tenant_inflight,
                    ),
                ):
                    self._enforce_rate(
                        conn,
                        operation=operation.value,
                        column=column,
                        key=key,
                        limit=rate,
                        cutoff=cutoff,
                        now=now,
                        window=policy.window_seconds,
                    )
                    self._enforce_inflight(
                        conn,
                        operation=operation.value,
                        column=column,
                        key=key,
                        limit=inflight,
                        now=now,
                    )
                conn.execute(
                    "INSERT INTO candidate_admission_attempts VALUES (?, ?, ?, ?, ?)",
                    (lease_id, operation.value, owner, tenant, now),
                )
                conn.execute(
                    "INSERT INTO candidate_admission_leases VALUES (?, ?, ?, ?, ?)",
                    (
                        lease_id,
                        operation.value,
                        owner,
                        tenant,
                        now + policy.lease_seconds,
                    ),
                )
        except sqlite3.Error as exc:
            raise CandidateAdmissionUnavailable("Admission storage unavailable") from exc
        return CandidateAdmissionLease(lease_id=lease_id)

    def release(self, *, lease: CandidateAdmissionLease) -> None:
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    "DELETE FROM candidate_admission_leases WHERE lease_id = ?",
                    (lease.lease_id,),
                )
        except sqlite3.Error as exc:
            raise CandidateAdmissionUnavailable("Admission release failed") from exc
