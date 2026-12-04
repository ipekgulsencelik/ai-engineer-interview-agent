"""Checkpointer factory for the interview graph.

SQLite (default) makes interviews durable: they survive API restarts and a
candidate can resume after a browser refresh. The file contains candidate
answers, which are personal data; it is git-ignored and should be treated
like any other user database.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver


def build_interview_checkpointer(
    db_path: Path | str | None, *, database_url: str = ""
) -> BaseCheckpointSaver:
    """PostgreSQL when database_url is set, else SQLite at db_path, else
    in-memory when both are empty."""
    if database_url.strip():
        return _postgres_checkpointer(database_url)
    if not db_path:
        return InMemorySaver()

    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # FastAPI runs sync routes in a thread pool: share one connection across
    # threads (SqliteSaver serialises access with its own lock).
    connection = sqlite3.connect(path, check_same_thread=False)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")
    saver = SqliteSaver(connection)
    saver.setup()
    return saver


def is_durable(checkpointer: BaseCheckpointSaver) -> bool:
    return not isinstance(checkpointer, InMemorySaver)


def _postgres_checkpointer(database_url: str) -> BaseCheckpointSaver:
    """Pooled PostgresSaver; the pool lives as long as the process."""
    try:
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
    except ImportError as exc:  # optional: requirements-postgres.txt
        raise RuntimeError(
            "INTERVIEW_DATABASE_URL needs the PostgreSQL packages: "
            "uv pip install -r requirements-postgres.txt"
        ) from exc

    from src.infrastructure.persistence.postgres_pools import register

    pool = register(ConnectionPool(
        conninfo=database_url,
        min_size=1,
        max_size=8,
        # PostgresSaver's documented connection settings.
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    ))
    saver = PostgresSaver(pool)
    saver.setup()
    return saver


def close_checkpointer(checkpointer: BaseCheckpointSaver) -> None:
    """Release the PostgreSQL pool or SQLite connection behind a checkpointer."""
    resource = getattr(checkpointer, "conn", None)
    close = getattr(resource, "close", None)
    if callable(close):
        close()
