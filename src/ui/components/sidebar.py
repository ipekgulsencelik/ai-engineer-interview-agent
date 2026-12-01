from __future__ import annotations

import streamlit as st

from src.ui.auth_state import current_user, sign_out
from src.ui.exceptions.api_client_error import APIClientError
from src.ui.services.api_client import APIClient

from src.ui.constants.navigation import (
    NAVIGATION_LABEL,
    NAVIGATION_OPTIONS,
    NAVIGATION_REQUEST_KEY,
    NAVIGATION_STATE_KEY,
    SIDEBAR_TITLE,
)
from src.ui.enums.navigation_page import (
    NavigationPage,
)


class Sidebar:
    """
    Main navigation sidebar.
    """

    @staticmethod
    def render() -> NavigationPage:
        # Opening a link with ?interview=<id> (or refreshing during an
        # interview) lands on the interview page, which resumes it.
        if NAVIGATION_STATE_KEY not in st.session_state and st.query_params.get("interview"):
            st.session_state[NAVIGATION_REQUEST_KEY] = NavigationPage.INTERVIEW

        requested = st.session_state.pop(NAVIGATION_REQUEST_KEY, None)
        if requested is not None:
            st.session_state[NAVIGATION_STATE_KEY] = requested

        sidebar = st.sidebar

        sidebar.title(
            SIDEBAR_TITLE,
        )

        page = sidebar.radio(
            NAVIGATION_LABEL,
            NAVIGATION_OPTIONS,
            key=NAVIGATION_STATE_KEY,
        )
        Sidebar._render_account(sidebar)
        return page

    @staticmethod
    def _render_account(sidebar) -> None:
        user = current_user()
        if user is None:
            return
        sidebar.divider()
        sidebar.caption(f"Signed in as **{user['username']}**")
        if sidebar.button("Sign out"):
            try:
                APIClient.logout()
            except APIClientError:
                pass  # already invalid server-side; forget it locally anyway
            sign_out()
            st.query_params.clear()
            st.rerun()
        with sidebar.expander("Delete account"):
            st.caption("Deletes your account and all your interviews and answers. This cannot be undone.")
            confirm = st.text_input("Type your username to confirm", key="delete_confirm")
            if st.button("Delete my account and data", type="primary", disabled=confirm != user["username"]):
                try:
                    APIClient.delete_account()
                except APIClientError as exc:
                    st.error(str(exc))
                    return
                sign_out()
                st.query_params.clear()
                st.rerun()