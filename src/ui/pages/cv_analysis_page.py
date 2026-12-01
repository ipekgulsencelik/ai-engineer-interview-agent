from __future__ import annotations

from typing import Any

import streamlit as st

from src.ui.components.market_notice import (
    demand_label,
    load_market,
    render_market_notice,
)
from src.ui.constants.navigation import NAVIGATION_REQUEST_KEY
from src.ui.enums.navigation_page import NavigationPage
from src.ui.exceptions.api_client_error import APIClientError
from src.ui.pages.interview_page import STATE_KEY as INTERVIEW_STATE_KEY
from src.ui.services.api_client import APIClient

STATE_KEY = "cv_analysis"
DEFAULT_INTERVIEW_LENGTH = 8
LEVEL_LABELS = {"JR": "Junior", "MID": "Mid-level", "SENIOR": "Senior"}


CATEGORY_LABELS = {
    "llm_fundamentals": "LLM fundamentals",
    "prompt_engineering": "Prompt engineering",
    "rag": "RAG",
    "vector_databases": "Vector databases",
    "langchain_agents": "LangChain / agents",
    "mlops": "MLOps",
    "evaluation": "Evaluation",
    "fine_tuning": "Fine-tuning",
}


def _label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category.replace("_", " "))


class CVAnalysisPage:
    """
    Upload a CV, see its coverage of the interview categories, and start an
    interview focused on the gaps.

    The CV is sent to the API once and is not stored by the UI; only the
    resulting profile is kept in st.session_state.
    """

    @staticmethod
    def render() -> None:
        st.title("CV Analysis")
        st.write(
            "Upload your CV (PDF). It is compared with the eight AI Engineer "
            "interview areas; the interview then starts with the areas your CV "
            "does not cover."
        )

        uploaded = st.file_uploader("CV (PDF, max 5 MB)", type=["pdf"])
        if uploaded is not None and st.button("Analyze CV", type="primary"):
            try:
                with st.spinner("Reading your CV..."):
                    st.session_state[STATE_KEY] = APIClient.analyze_cv(
                        filename=uploaded.name,
                        content=uploaded.getvalue(),
                    )
            except APIClientError as exc:
                st.error(f"CV analysis failed: {exc}")
                return

        analysis = st.session_state.get(STATE_KEY)
        if analysis:
            market = load_market()
            render_market_notice(market)
            CVAnalysisPage._render_analysis(analysis, market)

    @staticmethod
    def _render_analysis(analysis: dict[str, Any], market: dict[str, Any] | None) -> None:
        level = analysis["detected_level"]
        cols = st.columns(3)
        cols[0].metric("Detected level", LEVEL_LABELS.get(level, level))
        cols[1].metric("Experience", f"{analysis['years_of_experience']:g} years")
        cols[2].metric("Area coverage", f"{round(analysis['alignment_score'] * 100)}%")

        evidence: dict[str, list[str]] = analysis.get("category_evidence", {})
        left, right = st.columns(2)
        with left:
            st.subheader("Covered by your CV")
            if not analysis["matched_skills"]:
                st.caption("No interview area found in the CV.")
            for category in analysis["matched_skills"]:
                skills = ", ".join(evidence.get(category, []))
                st.markdown(f"- **{_label(category)}**" + (f" — {skills}" if skills else ""))
        with right:
            st.subheader("Gaps to practise")
            if not analysis["recommended_focus_areas"]:
                st.caption("Your CV covers every area.")
            for category in analysis["recommended_focus_areas"]:
                demand = demand_label(market, category)
                st.markdown(f"- {_label(category)}" + (f" — {demand}" if demand else ""))

        if analysis.get("skills"):
            with st.expander("All skills found"):
                st.write(", ".join(analysis["skills"]))

        st.divider()
        count = st.slider(
            "Interview length",
            min_value=3,
            max_value=20,
            value=DEFAULT_INTERVIEW_LENGTH,
        )
        if st.button("Start interview with this profile", type="primary"):
            CVAnalysisPage._start_interview(analysis, count)

    @staticmethod
    def _start_interview(analysis: dict[str, Any], count: int) -> None:
        try:
            started = APIClient.start_interview(
                starting_level=analysis["detected_level"],
                cv_skills=analysis.get("skills", []),
                focus_categories=analysis["recommended_focus_areas"],
                max_questions=count,
            )
        except APIClientError as exc:
            st.error(f"Could not start the interview: {exc}")
            return

        st.session_state[INTERVIEW_STATE_KEY] = {
            "session_id": started["session_id"],
            "question": started["question"],
            "progress": started["progress"],
            "last": None,
        }
        st.session_state[NAVIGATION_REQUEST_KEY] = NavigationPage.INTERVIEW
        st.rerun()
