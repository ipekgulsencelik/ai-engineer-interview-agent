"""JobIntel CLI + store: files in, weights/history out."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.infrastructure.market.market_data_store import (
    MarketDataError,
    MarketDataStore,
)
from src.scripts.run_job_intel import main

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def write_postings(directory: Path, descriptions: list[str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "job_postings.json").write_text(
        json.dumps(
            {
                "postings": [
                    {"title": "AI Engineer", "description": d, "posted_on": "2026-11-30", "source": "test"}
                    for d in descriptions
                ]
            }
        ),
        encoding="utf-8",
    )


def test_writes_weights_and_history_and_reports(tmp_path: Path, capsys) -> None:
    write_postings(tmp_path, ["RAG with Pinecone", "LangGraph agents and RAG"])

    assert main(["--dir", str(tmp_path)], now=NOW) == 0

    weights = json.loads((tmp_path / "question_weights.json").read_text(encoding="utf-8"))
    assert weights["posting_count"] == 2
    assert weights["categories"]["rag"]["weight"] == 1.0
    assert weights["categories"]["langchain_agents"]["weight"] == 0.5
    history = json.loads((tmp_path / "job_trends_history.json").read_text(encoding="utf-8"))
    assert len(history) == 1 and history[0]["rates"]["rag"] == 1.0
    assert "Analysed 2 postings" in capsys.readouterr().out


def test_second_run_records_trend_and_appends_history(tmp_path: Path) -> None:
    write_postings(tmp_path, ["RAG with Pinecone", "LangGraph agents"])
    main(["--dir", str(tmp_path)], now=NOW)
    write_postings(tmp_path, ["LangGraph agents", "CrewAI agents"])
    main(["--dir", str(tmp_path)], now=NOW + timedelta(days=7))

    snapshot = MarketDataStore(tmp_path).load_snapshot()
    assert snapshot is not None
    agents = snapshot.demand("langchain_agents")
    assert agents is not None and agents.trend == "up" and agents.previous_rate == 0.5
    assert len(MarketDataStore(tmp_path).load_history()) == 2


def test_missing_postings_file_fails_cleanly(tmp_path: Path, capsys) -> None:
    assert main(["--dir", str(tmp_path)], now=NOW) == 1
    assert "not found" in capsys.readouterr().err
    assert not (tmp_path / "question_weights.json").exists()


@pytest.mark.parametrize(
    "content",
    ["not json", '{"postings": "nope"}', '[{"title": "", "description": ""}]', '[{"title": "x", "posted_on": "yesterday"}]'],
)
def test_invalid_postings_are_rejected(tmp_path: Path, content: str) -> None:
    (tmp_path / "job_postings.json").write_text(content, encoding="utf-8")

    with pytest.raises(MarketDataError):
        MarketDataStore(tmp_path).load_postings()


def test_example_file_is_valid_and_marked_synthetic() -> None:
    example = Path(__file__).resolve().parents[2] / "data/market_data/job_postings.example.json"

    postings = MarketDataStore().load_postings(example)

    assert postings and all("synthetic" in p.title.lower() for p in postings)
