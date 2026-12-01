from __future__ import annotations

from typing import Any

import streamlit as st

from src.ui.exceptions.api_client_error import APIClientError
from src.ui.services.api_client import APIClient

TREND_ARROWS = {"up": "↑", "down": "↓", "stable": "→", "new": ""}


def load_market() -> dict[str, Any] | None:
    try:
        return APIClient.get_market()
    except APIClientError:
        return None


def render_market_notice(market: dict[str, Any] | None) -> None:
    """Warn when question weights are not based on recent job postings."""
    if market is None:
        return
    if not market["available"]:
        st.info(
            "No job market data yet: questions use the question bank's default "
            "weights. Run `python -m src.scripts.run_job_intel` to analyse postings."
        )
    elif market["stale"]:
        st.warning(
            f"Job market data is {market['age_days']:.0f} days old "
            f"({market['posting_count']} postings). Run JobIntel to refresh it."
        )


def demand_label(market: dict[str, Any] | None, category: str) -> str:
    """'68% of postings ↑' for a category, or '' without market data."""
    if not market or not market.get("available"):
        return ""
    for item in market["categories"]:
        if item["category"] == category:
            arrow = TREND_ARROWS.get(item["trend"], "")
            return f"{item['weight']:.0%} of postings {arrow}".strip()
    return ""
