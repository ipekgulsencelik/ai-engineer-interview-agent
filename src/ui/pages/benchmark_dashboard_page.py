from __future__ import annotations

import streamlit as st

from src.ui.constants.benchmark_page_texts import (
    BENCHMARK_DASHBOARD_TITLE,
    RUN_RETRIEVAL_BENCHMARK_BUTTON_LABEL,
)
from src.ui.presenters.benchmark_dashboard_presenter import (
    BenchmarkDashboardPresenter,
)
from src.ui.services.benchmark_dashboard_service import (
    BenchmarkDashboardService,
)


class BenchmarkDashboardPage:
    """
    Retrieval benchmark analytics dashboard.
    """

    @staticmethod
    def render() -> None:
        st.title(
            BENCHMARK_DASHBOARD_TITLE,
        )
        st.caption(
            "Measures semantic question retrieval: for each query in "
            "data/benchmark/retrieval_benchmark.json, does a question of the "
            "expected category appear in the top 5?"
        )

        if not st.button(
            RUN_RETRIEVAL_BENCHMARK_BUTTON_LABEL,
        ):
            return

        try:
            with st.spinner("Running the retrieval benchmark..."):
                result = BenchmarkDashboardService.run()
        except Exception as exc:  # noqa: BLE001 - model download, index, data
            st.error(
                f"The benchmark could not run ({type(exc).__name__}). It needs the "
                "embedding model and the question index: "
                "`python -m src.scripts.index_question_bank`."
            )
            return

        if not any(r.retrieved_count for r in result.results):
            st.warning(
                "Retrieval returned no questions: the index looks empty. "
                "Build it with `python -m src.scripts.index_question_bank`."
            )

        BenchmarkDashboardPresenter.render(
            result=result,
        )