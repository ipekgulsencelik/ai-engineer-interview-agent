"""Run the interview tests against PostgreSQL as well as SQLite.

With INTERVIEW_TEST_DATABASE_URL set (e.g. the CI PostgreSQL service), every
test gets its own schema and the app's INTERVIEW_DATABASE_URL points at it,
so the same API tests exercise the PostgreSQL checkpointer and ownership
store. Without the variable nothing changes.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from urllib.parse import quote

import pytest

TEST_DATABASE_URL = os.environ.get("INTERVIEW_TEST_DATABASE_URL", "").strip()


@pytest.fixture(autouse=True)
def _interview_postgres_schema(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    if not TEST_DATABASE_URL:
        yield
        return
    import psycopg
    from pydantic import SecretStr

    from src.config.settings import settings
    from src.infrastructure.persistence.postgres_pools import close_all

    schema = f"t_{uuid.uuid4().hex[:16]}"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    separator = "&" if "?" in TEST_DATABASE_URL else "?"
    url = f"{TEST_DATABASE_URL}{separator}options={quote(f'-csearch_path={schema}')}"
    monkeypatch.setattr(settings, "INTERVIEW_DATABASE_URL", SecretStr(url))
    try:
        yield
    finally:
        close_all()
        with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
