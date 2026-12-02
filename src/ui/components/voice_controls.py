"""Voice mode controls for the interview page (Faz 5, decision 16).

Voice is an optional toggle on top of the text answer box, never a
replacement: every failure (no microphone, provider down, quota) leaves the
text box working. The transcript is put into the answer box for the
candidate to check and edit; it is submitted through the ordinary text path.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from src.ui.exceptions.api_client_error import APIClientError
from src.ui.services.api_client import APIClient

STATUS_KEY = "voice_status"
TOGGLE_KEY = "voice_mode"
AUDIO_KEY = "voice_question_audio"
# Delivery metrics per question id, kept for this browser session only
# (recordings are not stored; see docs/voice-interview.md).
FLUENCY_KEY = "voice_fluency"
_OFF = {"enabled": False, "speech_to_text": False, "text_to_speech": False}


def answer_key(question_id: str) -> str:
    """Session key of the answer text area for this question."""
    return f"answer_text_{question_id}"


def voice_status() -> dict[str, Any]:
    """Asked once per browser session; any error means voice is off."""
    if STATUS_KEY not in st.session_state:
        try:
            st.session_state[STATUS_KEY] = {**_OFF, **APIClient.get_voice_status()}
        except APIClientError:
            st.session_state[STATUS_KEY] = dict(_OFF)
    return st.session_state[STATUS_KEY]


def render_voice_controls(question: dict[str, Any]) -> None:
    """Toggle, question playback and answer recording, when available."""
    status = voice_status()
    if not status["enabled"] or not (status["speech_to_text"] or status["text_to_speech"]):
        return
    if not st.toggle("🎙️ Voice mode", key=TOGGLE_KEY, help="Listen to the question and answer by speaking."):
        return

    question_id = question["id"]
    if status["text_to_speech"]:
        _render_playback(question_id)
    if status["speech_to_text"]:
        _render_recorder(question_id)
        fluency = st.session_state.get(FLUENCY_KEY, {}).get(question_id)
        if fluency:
            render_delivery(fluency)
    else:
        st.caption("Speech recognition is unavailable; type your answer below.")


def _render_playback(question_id: str) -> None:
    cache: dict[str, tuple[bytes, str]] = st.session_state.setdefault(AUDIO_KEY, {})
    if question_id not in cache:
        try:
            with st.spinner("Preparing the question audio..."):
                cache[question_id] = APIClient.get_question_audio(question_id=question_id)
        except APIClientError:
            st.caption("The question could not be read aloud this time; read it above.")
            return
        # Keep only the current question's audio in the session.
        for stale in [key for key in cache if key != question_id]:
            del cache[stale]
        autoplay = True
    else:
        autoplay = False
    content, media_type = cache[question_id]
    st.audio(content, format=media_type, autoplay=autoplay)


def _audio_input(label: str, *, key: str) -> Any:
    """Seam for tests: AppTest cannot drive the browser microphone widget."""
    return st.audio_input(label, key=key)


def _render_recorder(question_id: str) -> None:
    recording = _audio_input("Record your answer", key=f"recording_{question_id}")
    if recording is None:
        return
    if not st.button("Transcribe recording", key=f"transcribe_{question_id}"):
        return
    try:
        with st.spinner("Transcribing..."):
            result = APIClient.transcribe_answer(content=recording.getvalue())
    except APIClientError as exc:
        st.warning(f"Could not transcribe the recording ({exc}). Type your answer instead, or record again.")
        return
    if result.get("fluency"):
        st.session_state.setdefault(FLUENCY_KEY, {})[question_id] = result["fluency"]
    # Append, so a candidate can answer in several recordings or mix typing.
    key = answer_key(question_id)
    existing = str(st.session_state.get(key, "")).strip()
    st.session_state[key] = f"{existing} {result['text']}".strip()
    st.rerun()


def describe_delivery(fluency: dict[str, Any]) -> str:
    """One line: pace, pauses and filler words."""
    parts = []
    if fluency.get("words_per_minute") is not None:
        approx = "" if fluency.get("timed") else "~"
        parts.append(f"{approx}{fluency['words_per_minute']:.0f} words/min")
    if fluency.get("timed"):
        pauses = fluency["pauses"]
        text = f"{pauses} pause{'s' if pauses != 1 else ''}"
        if fluency.get("longest_pause_seconds"):
            text += f" (longest {fluency['longest_pause_seconds']:.1f} s)"
        parts.append(text)
    fillers = fluency.get("fillers", 0)
    filler_text = f"{fillers} filler word{'s' if fillers != 1 else ''}"
    top = fluency.get("top_fillers") or []
    if top:
        filler_text += " (" + ", ".join(f"{f['word']} ×{f['count']}" for f in top) + ")"
    parts.append(filler_text)
    return " · ".join(parts)


def render_delivery(fluency: dict[str, Any]) -> None:
    st.caption("🗣️ Delivery: " + describe_delivery(fluency) + ". Not part of the score.")
    for tip in fluency.get("tips", []):
        st.caption(f"→ {tip}")


def delivery_summary(by_question: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Totals over the voice answers of this interview, weighted by words."""
    answers = [f for f in by_question.values() if f.get("words")]
    if not answers:
        return None
    words = sum(f["words"] for f in answers)
    rated = [f for f in answers if f.get("words_per_minute") and f.get("speaking_seconds")]
    seconds = sum(f["speaking_seconds"] for f in rated)
    rate = round(sum(f["words"] for f in rated) / seconds * 60, 1) if seconds else None
    fillers = sum(f.get("fillers", 0) for f in answers)
    return {
        "answers": len(answers),
        "words_per_minute": rate,
        "fillers_per_100_words": round(fillers / words * 100, 1),
        "long_pauses": sum(f.get("long_pauses", 0) for f in answers),
    }


def render_delivery_summary() -> None:
    summary = delivery_summary(st.session_state.get(FLUENCY_KEY, {}))
    if summary is None:
        return
    st.subheader("Delivery (voice answers)")
    cols = st.columns(3)
    rate = summary["words_per_minute"]
    cols[0].metric("Pace", f"{rate:.0f} wpm" if rate is not None else "–", help="About 120-160 is comfortable.")
    cols[1].metric("Fillers per 100 words", f"{summary['fillers_per_100_words']:.1f}", help="Under 3 is good.")
    cols[2].metric("Long pauses", summary["long_pauses"], help="Silences of 2 seconds or more.")
    st.caption(
        f"Over {summary['answers']} spoken answer(s) in this browser session. Delivery is feedback only; "
        "the scores above grade what you said."
    )
