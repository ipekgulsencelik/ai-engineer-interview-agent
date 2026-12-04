from __future__ import annotations

from pathlib import Path

from src.infrastructure.loaders.benchmark_dataset_loader import (
    BenchmarkDatasetLoader,
)
from src.application.services.retrieval_benchmark_service import (
    RetrievalBenchmarkService,
)
from src.infrastructure.containers.service_container import ServiceContainer
from src.ui.models.benchmark_dashboard_result import (
    BenchmarkDashboardResult,
)


class BenchmarkDashboardService:
    """
    Benchmark dashboard orchestration service.
    """

    @staticmethod
    def run() -> BenchmarkDashboardResult:
        dataset = BenchmarkDatasetLoader().load(
            Path(
                "data/benchmark/retrieval_benchmark.json",
            ),
        )

        # The app's own wiring (embedding model, Chroma index, settings).
        retrieval_service = ServiceContainer().question_retrieval_service

        benchmark_service = RetrievalBenchmarkService(
            retrieval_service=retrieval_service,
        )

        results = benchmark_service.run(
            dataset=dataset,
            top_k=5,
        )

        summary = benchmark_service.summarize(
            results=results,
        )

        return BenchmarkDashboardResult(
            summary=summary,
            results=results,
        )