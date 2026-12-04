"""Retrieval benchmark end to end: real dataset, real Chroma index, app wiring.

The embedder is the deterministic offline one from the indexing test, so no
model download is needed; the numbers measure the pipeline, not model quality.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("chromadb")

from src.application.services.retrieval_benchmark_service import (  # noqa: E402
    RetrievalBenchmarkService,
)
from src.domain.enums.question_category import QuestionCategory  # noqa: E402
from src.infrastructure.containers.service_container import ServiceContainer  # noqa: E402
from src.infrastructure.loaders.benchmark_dataset_loader import BenchmarkDatasetLoader  # noqa: E402
from tests.scripts.test_index_question_bank import BANK, HashEmbedder, _run  # noqa: E402

DATASET = Path(__file__).resolve().parents[3] / "data/benchmark/retrieval_benchmark.json"
BANK_CATEGORIES = {
    "llm_fundamentals",
    "prompt_engineering",
    "rag",
    "vector_databases",
    "langchain_agents",
    "mlops",
    "evaluation",
    "fine_tuning",
}


def test_dataset_covers_every_bank_category_evenly() -> None:
    cases = BenchmarkDatasetLoader().load(DATASET)

    assert len(cases) == 24
    assert {c.expected_category for c in cases} == BANK_CATEGORIES
    assert all(c.expected_category in set(QuestionCategory) for c in cases)
    assert len({c.query for c in cases}) == 24


def test_benchmark_runs_through_the_app_wiring(tmp_path: Path) -> None:
    _run(tmp_path, BANK)  # index the bank into tmp_path/chroma
    container = ServiceContainer(
        embedding_provider=HashEmbedder(),
        chroma_persist_directory=str(tmp_path / "chroma"),
        market_data_directory=tmp_path / "no-market",
        interview_db_path=None,
    )
    service = RetrievalBenchmarkService(retrieval_service=container.question_retrieval_service)

    results = service.run(dataset=BenchmarkDatasetLoader().load(DATASET), top_k=5)
    summary = service.summarize(results=results)

    assert summary.total == 24 and len(results) == 24
    assert all(0 < r.retrieved_count <= 5 for r in results)
    assert all(r.top_question_id for r in results)
    assert 0.0 <= summary.category_hit_rate <= 1.0
    assert summary.average_latency_seconds >= 0
