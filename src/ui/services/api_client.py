from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from src.ui.constants.api_routes import (
    BASE_API_URL,
    EVALUATION_ROUTE,
    AUTH_ROUTE,
    CV_ANALYSIS_ROUTE,
    INTERVIEW_SESSIONS_ROUTE,
    MARKET_ROUTE,
    NEXT_QUESTION_ROUTE,
)
from src.ui.constants.api_timeouts import (
    EVALUATION_TIMEOUT_SECONDS,
    NEXT_QUESTION_TIMEOUT_SECONDS,
)
from src.ui.auth_state import auth_headers, expire_session
from src.ui.exceptions.api_client_error import APIUnauthorizedError
from src.ui.services.http_client import (
    HTTPClient,
)

T = TypeVar("T")


def _with_auth(call: Callable[..., T], **kwargs: Any) -> T:
    """Send the user's token; a 401 means it expired or was revoked."""
    try:
        return call(headers=auth_headers(), **kwargs)
    except APIUnauthorizedError:
        expire_session()
        raise  # not reached: expire_session reruns the script


class APIClient:
    """
    Streamlit frontend API client.

    Bu sınıf:
        - UI endpoint orchestration yapar
        - endpoint-specific payload oluşturur
        - HTTP implementation detaylarını gizler
    """

    @classmethod
    def get_next_question(
        cls,
        *,
        query: str,
        top_k: int = 5,
    ) -> dict[str, Any]:
        return _with_auth(
            HTTPClient.post_json,
            url=f"{BASE_API_URL}{NEXT_QUESTION_ROUTE}",
            payload={
                "query": query,
                "top_k": top_k,
            },
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    @classmethod
    def evaluate_answer(
        cls,
        *,
        question_id: str,
        answer: str,
    ) -> dict[str, Any]:
        return _with_auth(
            HTTPClient.post_json,
            url=f"{BASE_API_URL}{EVALUATION_ROUTE}",
            payload={
                "question_id": question_id,
                "answer": answer,
            },
            timeout=EVALUATION_TIMEOUT_SECONDS,
        )

    @classmethod
    def start_interview(
        cls,
        *,
        starting_level: str,
        cv_skills: list[str],
        max_questions: int,
        focus_categories: list[str] | None = None,
    ) -> dict[str, Any]:
        return _with_auth(
            HTTPClient.post_json,
            url=f"{BASE_API_URL}{INTERVIEW_SESSIONS_ROUTE}",
            payload={
                "starting_level": starting_level,
                "cv_skills": cv_skills,
                "focus_categories": focus_categories or [],
                "max_questions": max_questions,
            },
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    @classmethod
    def submit_interview_answer(
        cls,
        *,
        session_id: str,
        answer: str,
    ) -> dict[str, Any]:
        return _with_auth(
            HTTPClient.post_json,
            url=f"{BASE_API_URL}{INTERVIEW_SESSIONS_ROUTE}/{session_id}/answers",
            payload={"answer": answer},
            timeout=EVALUATION_TIMEOUT_SECONDS,
        )

    @classmethod
    def get_interview(
        cls,
        *,
        session_id: str,
    ) -> dict[str, Any]:
        return _with_auth(
            HTTPClient.get_json,
            url=f"{BASE_API_URL}{INTERVIEW_SESSIONS_ROUTE}/{session_id}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    @classmethod
    def analyze_cv(
        cls,
        *,
        filename: str,
        content: bytes,
    ) -> dict[str, Any]:
        return _with_auth(
            HTTPClient.post_file,
            url=f"{BASE_API_URL}{CV_ANALYSIS_ROUTE}",
            field="file",
            filename=filename,
            content=content,
            content_type="application/pdf",
            timeout=EVALUATION_TIMEOUT_SECONDS,
        )

    @classmethod
    def get_market(cls) -> dict[str, Any]:
        return _with_auth(
            HTTPClient.get_json,
            url=f"{BASE_API_URL}{MARKET_ROUTE}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    # ------------------------------------------------------------- accounts

    @classmethod
    def register(cls, *, username: str, password: str) -> dict[str, Any]:
        return HTTPClient.post_json(
            url=f"{BASE_API_URL}{AUTH_ROUTE}/register",
            payload={"username": username, "password": password},
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    @classmethod
    def login(cls, *, username: str, password: str) -> dict[str, Any]:
        return HTTPClient.post_json(
            url=f"{BASE_API_URL}{AUTH_ROUTE}/login",
            payload={"username": username, "password": password},
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    @classmethod
    def logout(cls) -> None:
        HTTPClient.request(
            "POST",
            url=f"{BASE_API_URL}{AUTH_ROUTE}/logout",
            headers=auth_headers(),
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    @classmethod
    def delete_account(cls) -> None:
        HTTPClient.request(
            "DELETE",
            url=f"{BASE_API_URL}{AUTH_ROUTE}/me",
            headers=auth_headers(),
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )
