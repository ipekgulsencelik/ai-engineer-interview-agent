"""JobIntel analysis: demand per category, dedupe, window, trends."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from src.application.services.market_analysis_service import (
    MarketAnalysisService,
    NoPostingsError,
)
from src.domain.market.market_snapshot import JobPosting, Trend

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
service = MarketAnalysisService()


def posting(description: str, *, title: str = "AI Engineer", days_ago: int | None = 1) -> JobPosting:
    posted = None if days_ago is None else date.fromordinal(NOW.date().toordinal() - days_ago)
    return JobPosting(title=title, description=description, posted_on=posted)


POSTINGS = [
    posting("RAG with LangChain and Pinecone"),
    posting("Agents with LangGraph; RAG evaluation with RAGAS"),
    posting("Fine-tuning with LoRA; Docker"),
    posting("Retrieval-augmented generation and prompt engineering"),
]


def test_mention_rate_is_share_of_postings() -> None:
    snapshot = service.analyze(POSTINGS, now=NOW)

    assert snapshot.posting_count == 4
    weights = snapshot.weights()
    assert weights["rag"] == 0.75  # 3 of 4 postings
    assert weights["langchain_agents"] == 0.5
    assert weights["fine_tuning"] == 0.25
    assert weights["llm_fundamentals"] == 0.0
    assert set(weights) == {
        "llm_fundamentals", "prompt_engineering", "rag", "vector_databases",
        "langchain_agents", "mlops", "evaluation", "fine_tuning",
    }
    assert snapshot.ranked_categories()[0] == "rag"


def test_category_counted_once_per_posting() -> None:
    snapshot = service.analyze([posting("RAG, RAG, retrieval, reranking, BM25")], now=NOW)

    rag = snapshot.demand("rag")
    assert rag is not None
    assert rag.postings == 1 and rag.mention_rate == 1.0
    assert set(rag.top_skills) == {"rag", "retrieval", "reranking", "bm25"}


def test_duplicate_postings_are_counted_once() -> None:
    duplicate = posting("RAG with  LangChain and Pinecone!")
    snapshot = service.analyze([*POSTINGS, duplicate], now=NOW)

    assert snapshot.posting_count == 4


def test_old_postings_are_outside_the_window_but_undated_ones_count() -> None:
    old = posting("Fine-tuning with QLoRA", days_ago=60)
    undated = posting("MLOps with Kubernetes", days_ago=None)

    snapshot = service.analyze([old, undated], now=NOW, window_days=30)

    assert snapshot.posting_count == 1
    assert snapshot.weights()["fine_tuning"] == 0.0
    assert snapshot.weights()["mlops"] == 1.0


def test_no_recent_postings_is_an_error() -> None:
    with pytest.raises(NoPostingsError):
        service.analyze([posting("RAG", days_ago=90)], now=NOW, window_days=30)


def test_trend_against_previous_snapshot() -> None:
    previous = service.analyze(POSTINGS, now=NOW)  # rag 0.75, agents 0.5, mlops 0.25
    current = service.analyze(
        [
            posting("RAG and LangGraph agents"),
            posting("RAG and tool calling agents"),
            posting("RAG, agents, vector database"),
            posting("Agents with CrewAI"),
        ],
        now=NOW,
        previous=previous,
    )

    def trend(category: str) -> Trend:
        demand = current.demand(category)
        assert demand is not None
        return demand.trend

    assert trend("langchain_agents") == Trend.UP  # 0.50 -> 1.00
    assert trend("rag") == Trend.STABLE  # 0.75 -> 0.75
    assert trend("mlops") == Trend.DOWN  # 0.25 -> 0.00
    assert current.demand("rag").previous_rate == 0.75  # type: ignore[union-attr]


def test_first_run_trend_is_new() -> None:
    snapshot = service.analyze(POSTINGS, now=NOW)

    assert {c.trend for c in snapshot.categories} == {Trend.NEW}


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        (0.55, 0.60, Trend.UP),  # 0.60 - 0.55 == 0.0499... in floating point
        (0.60, 0.55, Trend.DOWN),
        (0.30, 0.35, Trend.UP),
        (0.30, 0.3499, Trend.STABLE),
    ],
)
def test_trend_threshold_is_inclusive_despite_float_error(previous, current, expected) -> None:
    assert MarketAnalysisService._trend(current, previous) == expected
