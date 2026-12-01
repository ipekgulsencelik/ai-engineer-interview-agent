"""Application database (SQLite): users, tokens, login failures, interview owners.

Separate from the LangGraph checkpoint database: this one holds identities
and ownership, that one holds interview contents. Deleting a user cascades to
their tokens and ownership rows; interview contents are deleted by the caller
through the interview graph (see the account deletion route).
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from src.application.auth.auth_service import User

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_tokens_user ON auth_tokens(user_id);
CREATE TABLE IF NOT EXISTS login_failures (
    username TEXT NOT NULL,
    at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS login_failures_user ON login_failures(username, at);
CREATE TABLE IF NOT EXISTS interviews (
    session_id TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS interviews_user ON interviews(user_id, created_at);
"""


class AppDatabase:
    def __init__(self, path: Path | str | None) -> None:
        """path None or "" = in-memory database (tests)."""
        target = ":memory:"
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            target = str(path)
        self._conn = sqlite3.connect(target, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            if target != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            self._conn.executescript(SCHEMA)

    def execute(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self._lock, self._conn:
            return self._conn.execute(sql, params).fetchall()


class SqliteAuthRepository:
    def __init__(self, db: AppDatabase) -> None:
        self._db = db

    def create_user(self, *, user: User, password_hash: str) -> None:
        self._db.execute(
            "INSERT INTO users (id, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (user.id, user.username, password_hash, user.created_at.isoformat()),
        )

    def find_user(self, username: str) -> tuple[User, str] | None:
        rows = self._db.execute(
            "SELECT id, username, created_at, password_hash FROM users WHERE username = ?",
            (username,),
        )
        if not rows:
            return None
        uid, name, created, password_hash = rows[0]
        return User(id=uid, username=name, created_at=datetime.fromisoformat(created)), password_hash

    def get_user(self, user_id: str) -> User | None:
        rows = self._db.execute("SELECT id, username, created_at FROM users WHERE id = ?", (user_id,))
        if not rows:
            return None
        uid, name, created = rows[0]
        return User(id=uid, username=name, created_at=datetime.fromisoformat(created))

    def delete_user(self, user_id: str) -> None:
        username = self._db.execute("SELECT username FROM users WHERE id = ?", (user_id,))
        self._db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        if username:
            self.clear_failures(username[0][0])

    def save_token(self, *, token_hash: str, user_id: str, expires_at: datetime) -> None:
        self._db.execute(
            "INSERT INTO auth_tokens (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (token_hash, user_id, expires_at.isoformat()),
        )

    def find_token(self, token_hash: str) -> tuple[str, datetime] | None:
        rows = self._db.execute(
            "SELECT user_id, expires_at FROM auth_tokens WHERE token_hash = ?", (token_hash,)
        )
        if not rows:
            return None
        return rows[0][0], datetime.fromisoformat(rows[0][1])

    def delete_token(self, token_hash: str) -> None:
        self._db.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (token_hash,))

    def record_failure(self, *, username: str, at: datetime) -> None:
        self._db.execute(
            "INSERT INTO login_failures (username, at) VALUES (?, ?)", (username, at.isoformat())
        )

    def count_failures(self, *, username: str, since: datetime) -> int:
        rows = self._db.execute(
            "SELECT COUNT(*) FROM login_failures WHERE username = ? AND at >= ?",
            (username, since.isoformat()),
        )
        return int(rows[0][0])

    def clear_failures(self, username: str) -> None:
        self._db.execute("DELETE FROM login_failures WHERE username = ?", (username,))


class InterviewOwnership:
    """Which user owns which interview (LangGraph thread)."""

    def __init__(self, db: AppDatabase) -> None:
        self._db = db

    def assign(self, *, session_id: str, user_id: str, at: datetime) -> None:
        self._db.execute(
            "INSERT INTO interviews (session_id, user_id, created_at) VALUES (?, ?, ?)",
            (session_id, user_id, at.isoformat()),
        )

    def owner_of(self, session_id: str) -> str | None:
        rows = self._db.execute("SELECT user_id FROM interviews WHERE session_id = ?", (session_id,))
        return rows[0][0] if rows else None

    def interviews_of(self, user_id: str) -> list[tuple[str, datetime]]:
        rows = self._db.execute(
            "SELECT session_id, created_at FROM interviews WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        )
        return [(sid, datetime.fromisoformat(created)) for sid, created in rows]
