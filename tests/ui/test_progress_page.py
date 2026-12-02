"""My Progress page: history, chart, practice and the demo-mode message."""

from __future__ import annotations

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402


def _signed_in() -> None:
    from src.ui.pages.progress_page import ProgressPage
    from src.ui.services.api_client import APIClient

    point = lambda sid, day, score: {  # noqa: E731
        "session_id": sid,
        "started_at": f"2026-11-0{day}T10:00:00Z",
        "average_score": score,
    }
    APIClient.list_interviews = classmethod(  # type: ignore[method-assign]
        lambda cls: {
            "interviews": [
                {
                    "session_id": "open-1",
                    "started_at": "2026-11-03T10:00:00Z",
                    "finished": False,
                    "answered": 1,
                    "max_questions": 4,
                    "final_level": "MID",
                    "average_score": 5.0,
                    "category_scores": {"rag": 5.0},
                },
                {
                    "session_id": "done-1",
                    "started_at": "2026-11-01T10:00:00Z",
                    "finished": True,
                    "answered": 2,
                    "max_questions": 2,
                    "final_level": "JR",
                    "average_score": 4.0,
                    "category_scores": {"rag": 3.0, "mlops": 5.0},
                },
            ]
        }
    )
    APIClient.get_progress = classmethod(  # type: ignore[method-assign]
        lambda cls: {
            "sessions_with_answers": 2,
            "categories": [
                {
                    "category": "rag",
                    "points": [point("done-1", 1, 3.0), point("open-1", 3, 5.0)],
                    "first_score": 3.0,
                    "latest_score": 5.0,
                    "change": 2.0,
                    "trend": "improving",
                },
                {
                    "category": "mlops",
                    "points": [point("done-1", 1, 5.0)],
                    "first_score": 5.0,
                    "latest_score": 5.0,
                    "change": 0.0,
                    "trend": "single",
                },
            ],
            "weakest_categories": ["mlops", "rag"],
        }
    )

    APIClient.get_reviews = classmethod(  # type: ignore[method-assign]
        lambda cls: {
            "now": "2026-11-15T10:00:00Z",
            "due": [
                {
                    "question_id": "rag_mid_003",
                    "category": "rag",
                    "question": "How do you evaluate a RAG pipeline?",
                    "last_score": 4.0,
                    "last_answered_at": "2026-11-01T10:00:00Z",
                    "attempts": 1,
                    "streak": 0,
                    "due_at": "2026-11-02T10:00:00Z",
                }
            ],
            "upcoming": [],
            "graduated": 2,
            "next_due_at": None,
        }
    )

    def start(cls, **kwargs):
        import streamlit as st

        st.session_state["practice_request"] = kwargs
        return {
            "session_id": "practice-1",
            "question": {
                "question_id": "q",
                "question": "Q?",
                "category": "mlops",
                "level": "MID",
            },
            "progress": {"answered": 0, "max_questions": 6, "finished": False},
        }

    APIClient.start_interview = classmethod(start)  # type: ignore[method-assign]
    ProgressPage.render()


def _demo_mode() -> None:
    from src.ui.exceptions.api_client_error import APIClientError
    from src.ui.pages.progress_page import ProgressPage
    from src.ui.services.api_client import APIClient

    APIClient.list_interviews = classmethod(  # type: ignore[method-assign]
        lambda cls: (_ for _ in ()).throw(APIClientError("sign-in", status_code=404))
    )
    ProgressPage.render()


def _offline() -> None:
    from src.ui.exceptions.api_client_error import APIClientError
    from src.ui.pages.progress_page import ProgressPage
    from src.ui.services.api_client import APIClient

    APIClient.list_interviews = classmethod(  # type: ignore[method-assign]
        lambda cls: (_ for _ in ()).throw(APIClientError("offline"))
    )
    ProgressPage.render()


def test_progress_shows_history_chart_and_trends() -> None:
    at = AppTest.from_function(_signed_in, default_timeout=30).run()

    assert not at.exception
    assert [m.value for m in at.metric][:1] == ["2"]
    assert at.dataframe, "trend table is shown"
    assert any(b.label == "Resume" for b in at.button)
    assert any("MLOps" in m.value for m in at.markdown)


def test_practise_starts_a_focused_interview() -> None:
    at = AppTest.from_function(_signed_in, default_timeout=30).run()
    next(b for b in at.button if b.label == "Practise these areas").click().run()

    assert not at.exception
    request = at.session_state["practice_request"]
    assert (
        request["focus_categories"] == ["mlops", "rag"]
        and request["starting_level"] == "MID"
    )
    assert at.session_state["interview"]["session_id"] == "practice-1"
    assert at.query_params["interview"] == ["practice-1"]


def test_resume_points_the_interview_page_at_the_unfinished_session() -> None:
    at = AppTest.from_function(_signed_in, default_timeout=30).run()
    next(b for b in at.button if b.label == "Resume").click().run()

    assert not at.exception
    assert at.query_params["interview"] == ["open-1"]


def test_demo_mode_explains_history_needs_sign_in() -> None:
    at = AppTest.from_function(_demo_mode, default_timeout=30).run()

    assert not at.exception
    assert any("signed in" in m.value for m in at.info)


def test_api_failure_is_reported() -> None:
    at = AppTest.from_function(_offline, default_timeout=30).run()

    assert not at.exception
    assert any("Could not load" in e.value for e in at.error)


def test_chart_keeps_interviews_started_in_the_same_minute_apart() -> None:
    from src.ui.pages.progress_page import chart_data

    same_minute = "2026-11-01T10:00"
    history = [  # API order: newest first
        {"session_id": "b", "started_at": same_minute + ":40Z"},
        {"session_id": "a", "started_at": same_minute + ":05Z"},
    ]
    progress = {
        "categories": [
            {
                "category": "rag",
                "points": [
                    {"session_id": "a", "average_score": 2.0},
                    {"session_id": "b", "average_score": 8.0},
                ],
            },
            {
                "category": "mlops",
                "points": [{"session_id": "b", "average_score": 5.0}],
            },
        ]
    }

    data, labels = chart_data(progress, history)

    assert labels == ["MLOps", "RAG"]
    assert data["interview"] == ["01 · 2026-11-01 10:00", "02 · 2026-11-01 10:00"]
    assert data["RAG"] == [2.0, 8.0]
    assert data["MLOps"] == [None, 5.0]


def test_due_reviews_show_the_earlier_score_and_start_a_review() -> None:
    at = AppTest.from_function(_signed_in, default_timeout=30).run()

    assert any("How do you evaluate a RAG pipeline?" in m.value for m in at.markdown)
    assert any("Last: 4.0/10, 14 days ago · attempt 2" in c.value for c in at.caption)
    assert any("2 reviewed question(s) mastered" in c.value for c in at.caption)

    next(b for b in at.button if b.label == "Review 1 due question").click().run()

    assert not at.exception
    request = at.session_state["practice_request"]
    assert request["review_due"] is True and request["max_questions"] == 1
    assert at.session_state["interview"]["session_id"] == "practice-1"
