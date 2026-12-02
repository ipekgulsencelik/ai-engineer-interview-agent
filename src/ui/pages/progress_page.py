from __future__ import annotations

from datetime import datetime
from typing import Any

import streamlit as st

from src.ui.constants.navigation import NAVIGATION_REQUEST_KEY
from src.ui.enums.navigation_page import NavigationPage
from src.ui.exceptions.api_client_error import APIClientError
from src.ui.pages.cv_analysis_page import CATEGORY_LABELS
from src.ui.pages.interview_page import QUERY_KEY, STATE_KEY, begin_interview
from src.ui.security.streamlit_interview_auth import require_interview_login
from src.ui.services.api_client import APIClient

TREND_LABELS = {
    "improving": "↑ improving",
    "declining": "↓ declining",
    "steady": "→ steady",
    "single": "· one interview",
}
PRACTICE_LENGTH = 6
MAX_REVIEW_QUESTIONS = 10


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _parse(timestamp: str) -> datetime:
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00"))


def _label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category.replace("_", " "))


def chart_data(
    progress: dict[str, Any], history: list[dict[str, Any]]
) -> tuple[dict[str, list[Any]], list[str]]:
    """Chart columns: one row per interview, one column per category.

    Rows are keyed by session_id, so two interviews started in the same minute
    never share a row. A category an interview did not ask stays empty. Order
    follows the API history (newest first, ties by creation), reversed.
    """
    scores: dict[str, dict[str, float]] = {}
    for category in progress["categories"]:
        for point in category["points"]:
            row = scores.setdefault(point["session_id"], {})
            row[_label(category["category"])] = point["average_score"]
    ordered = [h for h in reversed(history) if h["session_id"] in scores]
    # Zero-padded index keeps the axis in time order and the labels unique.
    x = [
        f"{i:02d} · {h['started_at'][:16].replace('T', ' ')}"
        for i, h in enumerate(ordered, start=1)
    ]
    labels = sorted({label for row in scores.values() for label in row})
    columns: dict[str, list[Any]] = {"interview": x}
    for label in labels:
        columns[label] = [scores[h["session_id"]].get(label) for h in ordered]
    return columns, labels


class ProgressPage:
    """Past interviews and per-category progress for the signed-in user."""

    @staticmethod
    def render() -> None:
        if not require_interview_login():
            return
        st.title("My Progress")
        try:
            history = APIClient.list_interviews()["interviews"]
            progress = APIClient.get_progress()
            reviews = APIClient.get_reviews()
        except APIClientError as exc:
            if exc.status_code == 404:
                st.info(
                    "Interview history is available when you are signed in. "
                    "In the local demo mode (no sign-in) interviews are not linked to a person."
                )
                return
            st.error("Could not load your history. Please try again.")
            return

        if not history:
            st.info(
                "No interviews yet. Start one from the CV Analysis or Interview page."
            )
            return

        ProgressPage._render_overview(history, progress)
        latest = next((h for h in history if h["average_score"] is not None), None)
        ProgressPage._render_reviews(
            reviews, level=latest["final_level"] if latest else "JR"
        )
        if progress["categories"]:
            ProgressPage._render_chart(progress, history)
            ProgressPage._render_trends(progress)
        ProgressPage._render_history(history)

    @staticmethod
    def _render_reviews(reviews: dict[str, Any], *, level: str) -> None:
        st.subheader("Spaced repetition")
        due = reviews["due"]
        if due:
            st.write(
                f"{_plural(len(due), 'question')} you found hard before: due again."
            )
            now = _parse(reviews["now"])
            for item in due[:MAX_REVIEW_QUESTIONS]:
                days = (now - _parse(item["last_answered_at"])).days
                when = "today" if days == 0 else f"{_plural(days, 'day')} ago"
                st.markdown(f"**{_label(item['category'])}**: {item['question']}")
                st.caption(
                    f"Last: {item['last_score']:.1f}/10, {when} · attempt {item['attempts'] + 1}"
                )
            count = min(len(due), MAX_REVIEW_QUESTIONS)
            if st.button(f"Review {_plural(count, 'due question')}", type="primary"):
                ProgressPage._start_review(count, level=level)
        elif reviews["next_due_at"]:
            st.caption(
                f"Nothing due. Next review: {reviews['next_due_at'][:16].replace('T', ' ')} UTC "
                f"({_plural(len(reviews['upcoming']), 'question')} scheduled)."
            )
        else:
            st.caption(
                "Nothing to review: questions you score below 7/10 come back here."
            )
        if reviews["graduated"]:
            st.caption(
                f"✓ {reviews['graduated']} reviewed question(s) mastered (3 passes in a row)."
            )

    @staticmethod
    def _start_review(count: int, *, level: str) -> None:
        try:
            started = APIClient.start_interview(
                starting_level=level,
                cv_skills=[],
                max_questions=count,
                review_due=True,
            )
        except APIClientError as exc:
            st.error(f"Could not start the review: {exc}")
            return
        begin_interview(started)
        st.session_state[NAVIGATION_REQUEST_KEY] = NavigationPage.INTERVIEW
        st.rerun()

    @staticmethod
    def _render_overview(
        history: list[dict[str, Any]], progress: dict[str, Any]
    ) -> None:
        finished = [h for h in history if h["finished"]]
        latest = next((h for h in history if h["average_score"] is not None), None)
        cols = st.columns(3)
        cols[0].metric("Interviews", len(history), help=f"{len(finished)} finished")
        cols[1].metric(
            "Latest average", f"{latest['average_score']:.1f}/10" if latest else "–"
        )
        cols[2].metric("Latest level", latest["final_level"] if latest else "–")

        weakest = progress.get("weakest_categories", [])
        if weakest:
            st.subheader("Practise next")
            st.write(
                "Your lowest recent scores: "
                + ", ".join(f"**{_label(c)}**" for c in weakest)
                + "."
            )
            if st.button("Practise these areas", type="primary"):
                ProgressPage._practise(
                    weakest, level=latest["final_level"] if latest else "JR"
                )

    @staticmethod
    def _render_chart(progress: dict[str, Any], history: list[dict[str, Any]]) -> None:
        st.subheader("Scores over time")
        data, labels = chart_data(progress, history)
        st.line_chart(data, x="interview", y=labels, y_label="score (0-10)")

    @staticmethod
    def _render_trends(progress: dict[str, Any]) -> None:
        rows = [
            {
                "Area": _label(c["category"]),
                "First": c["first_score"],
                "Latest": c["latest_score"],
                "Change": c["change"],
                "Trend": TREND_LABELS.get(c["trend"], c["trend"]),
                "Interviews": len(c["points"]),
            }
            for c in sorted(progress["categories"], key=lambda c: c["latest_score"])
        ]
        st.dataframe(rows, hide_index=True, use_container_width=True)

    @staticmethod
    def _render_history(history: list[dict[str, Any]]) -> None:
        st.subheader("Interviews")
        for item in history:
            status = (
                "finished"
                if item["finished"]
                else f"{item['answered']}/{item['max_questions']} answered"
            )
            score = (
                f"{item['average_score']:.1f}/10"
                if item["average_score"] is not None
                else "–"
            )
            cols = st.columns([3, 2, 2, 2])
            cols[0].write(item["started_at"][:16].replace("T", " "))
            cols[1].write(status)
            cols[2].write(f"{score} · {item['final_level']}")
            if not item["finished"] and cols[3].button(
                "Resume", key=f"resume:{item['session_id']}"
            ):
                st.query_params[QUERY_KEY] = item["session_id"]
                st.session_state.pop(STATE_KEY, None)
                st.session_state[NAVIGATION_REQUEST_KEY] = NavigationPage.INTERVIEW
                st.rerun()

    @staticmethod
    def _practise(categories: list[str], *, level: str) -> None:
        try:
            started = APIClient.start_interview(
                starting_level=level,
                cv_skills=[],
                focus_categories=categories,
                max_questions=PRACTICE_LENGTH,
            )
        except APIClientError:
            st.error("Could not start the practice interview.")
            return
        begin_interview(started)
        st.session_state[NAVIGATION_REQUEST_KEY] = NavigationPage.INTERVIEW
        st.rerun()
