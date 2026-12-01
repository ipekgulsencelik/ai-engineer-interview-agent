"""CV page: show the analysis and start a gap-focused interview."""

from __future__ import annotations

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402


def _app() -> None:
    import streamlit as st

    from src.ui.components.sidebar import Sidebar
    from src.ui.enums.navigation_page import NavigationPage
    from src.ui.services.api_client import APIClient

    calls = st.session_state.setdefault("calls", [])

    def start(cls, **kwargs):
        calls.append(kwargs)
        return {
            "session_id": "s1",
            "question": {
                "id": "eval_mid_001",
                "text": "How do you evaluate a RAG system?",
                "category": "evaluation",
                "level": "MID",
                "question_type": "conceptual",
                "difficulty": 2,
            },
            "progress": {"current_level": "MID", "answered": 0, "max_questions": 8, "finished": False},
        }

    APIClient.start_interview = classmethod(start)  # type: ignore[method-assign]
    APIClient.get_market = classmethod(  # type: ignore[method-assign]
        lambda cls: {
            "available": True,
            "stale": True,
            "age_days": 9.0,
            "posting_count": 40,
            "categories": [
                {"category": "evaluation", "weight": 0.675, "postings": 27, "trend": "up", "top_skills": []}
            ],
        }
    )
    st.session_state.setdefault(
        "cv_analysis",
        {
            "detected_level": "MID",
            "years_of_experience": 3.0,
            "alignment_score": 0.75,
            "skills": ["langchain", "rag"],
            "matched_skills": ["rag", "langchain_agents"],
            "missing_skills": ["evaluation"],
            "recommended_focus_areas": ["evaluation"],
            "category_evidence": {"rag": ["rag"], "langchain_agents": ["langchain"]},
        },
    )

    if Sidebar.render() == NavigationPage.INTERVIEW:
        from src.ui.pages.interview_page import InterviewPage

        InterviewPage.render()
    else:
        from src.ui.pages.cv_analysis_page import CVAnalysisPage

        CVAnalysisPage.render()


def test_analysis_is_shown_and_starts_focused_interview() -> None:
    at = AppTest.from_function(_app).run()
    assert not at.exception
    assert any(m.value == "75%" for m in at.metric)
    assert any("LangChain / agents" in md.value for md in at.markdown)
    assert any("Evaluation — 68% of postings ↑" in md.value for md in at.markdown)
    assert any("9 days old" in w.value for w in at.warning)

    next(b for b in at.button if b.label == "Start interview with this profile").click().run()

    assert not at.exception
    assert at.session_state["calls"] == [
        {
            "starting_level": "MID",
            "cv_skills": ["langchain", "rag"],
            "focus_categories": ["evaluation"],
            "max_questions": 8,
        }
    ]
    assert any("How do you evaluate a RAG system?" in s.value for s in at.subheader)
