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


def build_interview_checkpointer(db_path: Path | str | None) -> BaseCheckpointSaver:
    """SQLite checkpointer at db_path, or in-memory when db_path is empty."""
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
