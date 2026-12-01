"""JobIntel: turn job postings into interview market weights.

Usage:
    uv run python -m src.scripts.run_job_intel
    uv run python -m src.scripts.run_job_intel --postings my_postings.json --days 14

Reads data/market_data/job_postings.json, writes question_weights.json and
appends to job_trends_history.json. Run it weekly (decision 10); the API picks
up the new weights without a restart.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from src.application.services.market_analysis_service import (
    DEFAULT_WINDOW_DAYS,
    MarketAnalysisService,
    NoPostingsError,
)
from src.domain.market.market_snapshot import MarketSnapshot, Trend
from src.infrastructure.market.market_data_store import (
    DEFAULT_MARKET_DIR,
    MarketDataError,
    MarketDataStore,
)

TREND_ARROWS = {Trend.UP: "↑", Trend.DOWN: "↓", Trend.STABLE: "→", Trend.NEW: "·"}


def report(snapshot: MarketSnapshot) -> str:
    lines = [
        f"Analysed {snapshot.posting_count} postings "
        f"(last {snapshot.window_days} days; sources: {', '.join(snapshot.sources)})",
        "",
        f"{'category':<20} {'demand':>7}  trend  top skills",
    ]
    for category in snapshot.ranked_categories():
        demand = snapshot.demand(category)
        assert demand is not None
        lines.append(
            f"{category:<20} {demand.mention_rate:>6.0%}   {TREND_ARROWS[demand.trend]:^5}  "
            f"{', '.join(demand.top_skills)}"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, *, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="JobIntel: postings -> market weights.")
    parser.add_argument("--postings", type=Path, help="postings JSON (default: <dir>/job_postings.json)")
    parser.add_argument("--dir", type=Path, default=DEFAULT_MARKET_DIR, help="market data directory")
    parser.add_argument("--days", type=int, default=DEFAULT_WINDOW_DAYS, help="only postings from the last N days")
    args = parser.parse_args(argv)

    store = MarketDataStore(args.dir)
    try:
        postings = store.load_postings(args.postings)
        snapshot = MarketAnalysisService().analyze(
            postings,
            now=now or datetime.now(UTC),
            window_days=args.days,
            previous=store.load_snapshot(),
        )
    except (MarketDataError, NoPostingsError) as exc:
        print(f"JobIntel: {exc}", file=sys.stderr)
        return 1

    store.save_snapshot(snapshot)
    print(report(snapshot))
    print(f"\nWrote {store.weights_path} and {store.history_path}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
