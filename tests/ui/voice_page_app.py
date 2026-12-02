"""Script body for the voice-mode AppTests (imported inside the app function)."""

from __future__ import annotations

QUESTION = {
    "id": "rag_jr_001",
    "text": "What is RAG?",
    "category": "rag",
    "level": "JR",
    "question_type": "conceptual",
    "difficulty": 1,
}


def page(
    status: dict | None,
    *,
    recording: bytes | None = None,
    transcribe_error: bool = False,
) -> None:
    import streamlit as st

    from src.ui.components import voice_controls
    from src.ui.exceptions.api_client_error import APIClientError
    from src.ui.pages import interview_page
    from src.ui.services.api_client import APIClient

    def get_status(cls):
        if status is None:
            raise APIClientError("offline")
        return status

    def transcribe(cls, *, content, filename="answer.wav"):
        st.session_state["uploaded"] = content
        if transcribe_error:
            raise APIClientError("Speech-to-text is unavailable", status_code=503)
        return {
            "text": "RAG retrieves context first",
            "provider": "fake",
            "fluency": {
                "words": 40,
                "speaking_seconds": 15.0,
                "words_per_minute": 160.0,
                "pauses": 2,
                "long_pauses": 1,
                "longest_pause_seconds": 2.4,
                "fillers": 3,
                "fillers_per_100_words": 7.5,
                "top_fillers": [
                    {"word": "um", "count": 2},
                    {"word": "like", "count": 1},
                ],
                "timed": True,
                "tips": [
                    "Many filler words (8 per 100 words): pause silently instead of saying them."
                ],
            },
        }

    def audio(cls, *, question_id):
        st.session_state["audio_requests"] = (
            st.session_state.get("audio_requests", 0) + 1
        )
        return b"ID3fake", "audio/mpeg"

    class Recording:
        def getvalue(self) -> bytes:
            return recording or b""

    APIClient.get_voice_status = classmethod(get_status)  # type: ignore[method-assign]
    APIClient.transcribe_answer = classmethod(transcribe)  # type: ignore[method-assign]
    APIClient.get_question_audio = classmethod(audio)  # type: ignore[method-assign]
    voice_controls._audio_input = lambda label, *, key: (
        Recording() if recording else None
    )  # type: ignore[assignment]

    if "interview" not in st.session_state:  # start once, like the real page
        interview_page.begin_interview(
            {
                "session_id": "s1",
                "question": QUESTION,
                "progress": {
                    "current_level": "JR",
                    "answered": 0,
                    "max_questions": 2,
                    "finished": False,
                },
            }
        )
    interview_page.InterviewPage._render_question(st.session_state["interview"])
