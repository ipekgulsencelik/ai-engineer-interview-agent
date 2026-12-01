"""File storage for JobIntel: postings in, weights and history out.

Files (data/market_data/):
    job_postings.json        input, a list of postings (see docs/jobintel.md)
    question_weights.json    latest MarketSnapshot, read by the interview
    job_trends_history.json  one compact entry per run, newest last

Writes are atomic (temp file + rename) so the API never reads a half-written
weights file while JobIntel runs.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

from src.domain.market.market_snapshot import (
    CategoryDemand,
    JobPosting,
    MarketSnapshot,
    Trend,
)

DEFAULT_MARKET_DIR = Path("data/market_data")
POSTINGS_FILE = "job_postings.json"
WEIGHTS_FILE = "question_weights.json"
HISTORY_FILE = "job_trends_history.json"
MAX_HISTORY_ENTRIES = 104  # two years of weekly runs
SCHEMA_VERSION = 1


class MarketDataError(ValueError):
    pass


class MarketDataStore:
    def __init__(self, directory: Path | str = DEFAULT_MARKET_DIR) -> None:
        self.directory = Path(directory)

    @property
    def weights_path(self) -> Path:
        return self.directory / WEIGHTS_FILE

    @property
    def history_path(self) -> Path:
        return self.directory / HISTORY_FILE

    # ---------------------------------------------------------------- input

    def load_postings(self, path: Path | str | None = None) -> list[JobPosting]:
        source = Path(path) if path else self.directory / POSTINGS_FILE
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise MarketDataError(f"Postings file not found: {source}") from exc
        except json.JSONDecodeError as exc:
            raise MarketDataError(f"Postings file is not valid JSON: {exc}") from exc

        items = payload.get("postings") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise MarketDataError('Expected a list of postings or {"postings": [...]}.')

        postings = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise MarketDataError(f"Posting #{index} must be an object.")
            try:
                postings.append(
                    JobPosting(
                        title=str(item.get("title", "")),
                        description=str(item.get("description", "")),
                        posted_on=_parse_date(item.get("posted_on")),
                        source=str(item.get("source") or "manual"),
                        url=item.get("url"),
                    )
                )
            except ValueError as exc:
                raise MarketDataError(f"Posting #{index}: {exc}") from exc
        return postings

    # -------------------------------------------------------------- weights

    def load_snapshot(self) -> MarketSnapshot | None:
        """The latest snapshot, or None if JobIntel has not run yet."""
        try:
            payload = json.loads(self.weights_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except json.JSONDecodeError as exc:
            raise MarketDataError(f"{self.weights_path} is not valid JSON.") from exc
        return _snapshot_from_dict(payload)

    def save_snapshot(self, snapshot: MarketSnapshot) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(self.weights_path, _snapshot_to_dict(snapshot))

        history = self.load_history()
        history.append(
            {
                "updated_at": snapshot.updated_at.isoformat(),
                "posting_count": snapshot.posting_count,
                "rates": snapshot.weights(),
            }
        )
        _atomic_write_json(self.history_path, history[-MAX_HISTORY_ENTRIES:])

    def load_history(self) -> list[dict[str, Any]]:
        try:
            history = json.loads(self.history_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        return history if isinstance(history, list) else []


def _parse_date(value: object) -> date | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError("posted_on must be a YYYY-MM-DD string.")
    return date.fromisoformat(value[:10])


def _snapshot_to_dict(snapshot: MarketSnapshot) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": snapshot.updated_at.isoformat(),
        "posting_count": snapshot.posting_count,
        "window_days": snapshot.window_days,
        "sources": list(snapshot.sources),
        "categories": {
            c.category: {
                "weight": c.mention_rate,
                "postings": c.postings,
                "trend": str(c.trend),
                "previous_weight": c.previous_rate,
                "top_skills": list(c.top_skills),
            }
            for c in snapshot.categories
        },
    }


def _snapshot_from_dict(payload: dict[str, Any]) -> MarketSnapshot:
    try:
        return MarketSnapshot(
            updated_at=datetime.fromisoformat(payload["updated_at"]),
            posting_count=int(payload["posting_count"]),
            window_days=int(payload.get("window_days", 0)),
            sources=tuple(payload.get("sources", ())),
            categories=tuple(
                CategoryDemand(
                    category=name,
                    mention_rate=float(values["weight"]),
                    postings=int(values.get("postings", 0)),
                    trend=Trend(values.get("trend", "new")),
                    previous_rate=values.get("previous_weight"),
                    top_skills=tuple(values.get("top_skills", ())),
                )
                for name, values in payload["categories"].items()
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketDataError(f"Invalid market snapshot: {exc}") from exc


def _atomic_write_json(path: Path, payload: object) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
