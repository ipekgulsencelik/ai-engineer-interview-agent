from __future__ import annotations

import os
from typing import Final

BASE_API_URL: Final[str] = os.environ.get(
    "INTERVIEW_API_URL",
    "http://127.0.0.1:8000",
).rstrip("/")

NEXT_QUESTION_ROUTE: Final[str] = (
    "/api/v1/retrieval/next-question"
)

EVALUATION_ROUTE: Final[str] = (
    "/api/v1/evaluations"
)

INTERVIEW_SESSIONS_ROUTE: Final[str] = (
    "/api/v1/interview/sessions"
)

CV_ANALYSIS_ROUTE: Final[str] = (
    "/api/v1/cv/analyze"
)

MARKET_ROUTE: Final[str] = (
    "/api/v1/market"
)

INTERVIEW_PROGRESS_ROUTE: Final[str] = (
    "/api/v1/interview/progress"
)

INTERVIEW_REVIEWS_ROUTE: Final[str] = (
    "/api/v1/interview/reviews"
)

VOICE_STATUS_ROUTE: Final[str] = (
    "/api/v1/voice/status"
)

VOICE_TRANSCRIPTIONS_ROUTE: Final[str] = (
    "/api/v1/voice/transcriptions"
)

VOICE_QUESTION_SPEECH_ROUTE: Final[str] = (
    "/api/v1/voice/questions/{question_id}/speech"
)

INTERVIEW_REPORT_ROUTE: Final[str] = (
    "/api/v1/interview/sessions/{session_id}/report"
)
