"""Per-browser-session sign-in state for the Streamlit UI.

The token lives only in this user's st.session_state (never in a shared
module or class), so concurrent users of one Streamlit server never see each
other's tokens. A browser refresh clears it: the user signs in again and an
interview in the URL is resumed.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

AUTH_KEY = "auth"


def current_user() -> dict[str, Any] | None:
    auth = st.session_state.get(AUTH_KEY)
    return auth["user"] if auth else None


def auth_headers() -> dict[str, str]:
    auth = st.session_state.get(AUTH_KEY)
    return {"Authorization": f"Bearer {auth['token']}"} if auth else {}


def sign_in(token_response: dict[str, Any]) -> None:
    st.session_state[AUTH_KEY] = {
        "token": token_response["access_token"],
        "user": token_response["user"],
    }


def sign_out() -> None:
    """Forget the token and any per-user page state."""
    for key in (AUTH_KEY, "interview", "cv_analysis"):
        st.session_state.pop(key, None)


NOTICE_KEY = "auth_notice"


def expire_session(message: str = "Your session has expired. Please sign in again.") -> None:
    """Called when the API rejects this user's token: back to the sign-in screen.

    st.rerun() raises Streamlit's own control-flow exception, so it passes
    through pages that catch APIClientError to show errors.
    """
    sign_out()
    st.session_state[NOTICE_KEY] = message
    st.rerun()


def pop_notice() -> str | None:
    return st.session_state.pop(NOTICE_KEY, None)
