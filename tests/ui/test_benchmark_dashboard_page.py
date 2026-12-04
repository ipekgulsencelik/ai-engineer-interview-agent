"""Benchmark Dashboard page (it used to crash on import from the nav menu)."""

from __future__ import annotations

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402


def _ok() -> None:
    from src.infrastructure.models.benchmark_result import BenchmarkResult
    from src.infrastructure.models.benchmark_summary import BenchmarkSummary
    from src.ui.models.benchmark_dashboard_result import BenchmarkDashboardResult
    from src.ui.pages.benchmark_dashboard_page import BenchmarkDashboardPage
    from src.ui.services.benchmark_dashboard_service import BenchmarkDashboardService

    result = BenchmarkResult(
        query="What does reranking add?",
        expected_category="rag",
        retrieved_count=5,
        top_question_id="rag_mid_002",
        top_score=0.82,
        category_hit=True,
        latency_seconds=0.01,
    )
    summary = BenchmarkSummary(
        total=1, category_hit_rate=1.0, average_latency_seconds=0.01, average_top_score=0.82
    )
    BenchmarkDashboardService.run = staticmethod(  # type: ignore[method-assign]
        lambda: BenchmarkDashboardResult(summary=summary, results=[result])
    )
    BenchmarkDashboardPage.render()


def _model_missing() -> None:
    from src.ui.pages.benchmark_dashboard_page import BenchmarkDashboardPage
    from src.ui.services.benchmark_dashboard_service import BenchmarkDashboardService

    def fail():
        raise OSError("model download blocked")

    BenchmarkDashboardService.run = staticmethod(fail)  # type: ignore[method-assign]
    BenchmarkDashboardPage.render()


def test_page_imports_and_runs_the_benchmark_on_demand() -> None:
    at = AppTest.from_function(_ok, default_timeout=30).run()
    assert not at.exception and at.title[0].value == "Benchmark Dashboard"

    at.button[0].click().run()

    assert not at.exception
    assert not at.error and not at.warning


def test_page_explains_a_missing_model_or_index() -> None:
    at = AppTest.from_function(_model_missing, default_timeout=30).run()
    at.button[0].click().run()

    assert not at.exception
    assert any("index_question_bank" in e.value and "OSError" in e.value for e in at.error)
