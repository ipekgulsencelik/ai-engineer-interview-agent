from __future__ import annotations

from typing import Any
from urllib.parse import quote

from src.ui.constants.api_routes import (
    BASE_API_URL,
    EVALUATION_ROUTE,
    CV_ANALYSIS_ROUTE,
    INTERVIEW_PROGRESS_ROUTE,
    INTERVIEW_REPORT_ROUTE,
    INTERVIEW_REVIEWS_ROUTE,
    VOICE_QUESTION_SPEECH_ROUTE,
    VOICE_STATUS_ROUTE,
    VOICE_TRANSCRIPTIONS_ROUTE,
    INTERVIEW_SESSIONS_ROUTE,
    MARKET_ROUTE,
    NEXT_QUESTION_ROUTE,
)
from src.ui.constants.api_timeouts import (
    EVALUATION_TIMEOUT_SECONDS,
    NEXT_QUESTION_TIMEOUT_SECONDS,
)
from src.ui.security.streamlit_interview_auth import interview_api_headers
from src.ui.services.http_client import (
    HTTPClient,
)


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
        return HTTPClient.post_json(
            url=f"{BASE_API_URL}{NEXT_QUESTION_ROUTE}",
            payload={
                "query": query,
                "top_k": top_k,
            },
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def evaluate_answer(
        cls,
        *,
        question_id: str,
        answer: str,
    ) -> dict[str, Any]:
        return HTTPClient.post_json(
            url=f"{BASE_API_URL}{EVALUATION_ROUTE}",
            payload={
                "question_id": question_id,
                "answer": answer,
            },
            timeout=EVALUATION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def start_interview(
        cls,
        *,
        starting_level: str,
        cv_skills: list[str],
        max_questions: int,
        focus_categories: list[str] | None = None,
        review_due: bool = False,
    ) -> dict[str, Any]:
        return HTTPClient.post_json(
            url=f"{BASE_API_URL}{INTERVIEW_SESSIONS_ROUTE}",
            payload={
                "starting_level": starting_level,
                "cv_skills": cv_skills,
                "focus_categories": focus_categories or [],
                "max_questions": max_questions,
                "review_due": review_due,
            },
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def submit_interview_answer(
        cls,
        *,
        session_id: str,
        answer: str,
    ) -> dict[str, Any]:
        return HTTPClient.post_json(
            url=f"{BASE_API_URL}{INTERVIEW_SESSIONS_ROUTE}/{session_id}/answers",
            payload={"answer": answer},
            timeout=EVALUATION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def get_interview(
        cls,
        *,
        session_id: str,
    ) -> dict[str, Any]:
        return HTTPClient.get_json(
            url=f"{BASE_API_URL}{INTERVIEW_SESSIONS_ROUTE}/{session_id}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def get_interview_report(cls, *, session_id: str) -> dict[str, Any]:
        return HTTPClient.get_json(
            url=f"{BASE_API_URL}{INTERVIEW_REPORT_ROUTE.format(session_id=quote(session_id, safe=''))}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def list_interviews(cls) -> dict[str, Any]:
        return HTTPClient.get_json(
            url=f"{BASE_API_URL}{INTERVIEW_SESSIONS_ROUTE}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def get_progress(cls) -> dict[str, Any]:
        return HTTPClient.get_json(
            url=f"{BASE_API_URL}{INTERVIEW_PROGRESS_ROUTE}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def analyze_cv(
        cls,
        *,
        filename: str,
        content: bytes,
    ) -> dict[str, Any]:
        return HTTPClient.post_file(
            url=f"{BASE_API_URL}{CV_ANALYSIS_ROUTE}",
            field="file",
            filename=filename,
            content=content,
            content_type="application/pdf",
            timeout=EVALUATION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def get_market(cls) -> dict[str, Any]:
        return HTTPClient.get_json(
            url=f"{BASE_API_URL}{MARKET_ROUTE}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
        )

    @classmethod
    def get_reviews(cls) -> dict[str, Any]:
        return HTTPClient.get_json(
            url=f"{BASE_API_URL}{INTERVIEW_REVIEWS_ROUTE}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    # Voice mode (Faz 5) --------------------------------------------------

    @classmethod
    def get_voice_status(cls) -> dict[str, Any]:
        return HTTPClient.get_json(
            url=f"{BASE_API_URL}{VOICE_STATUS_ROUTE}",
            timeout=NEXT_QUESTION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def transcribe_answer(cls, *, content: bytes, filename: str = "answer.wav") -> dict[str, Any]:
        return HTTPClient.post_file(
            url=f"{BASE_API_URL}{VOICE_TRANSCRIPTIONS_ROUTE}",
            field="audio",
            filename=filename,
            content=content,
            content_type="audio/wav",
            timeout=EVALUATION_TIMEOUT_SECONDS,
            headers=interview_api_headers(),
        )

    @classmethod
    def get_question_audio(cls, *, question_id: str) -> tuple[bytes, str]:
        return HTTPClient.get_bytes(
            url=f"{BASE_API_URL}{VOICE_QUESTION_SPEECH_ROUTE.format(question_id=quote(question_id, safe=''))}",
            timeout=EVALUATION_TIMEOUT_SECONDS,
            max_bytes=5 * 1024 * 1024,
            headers=interview_api_headers(),
        )
