from __future__ import annotations

import streamlit as st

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

        return sidebar.radio(
            NAVIGATION_LABEL,
            NAVIGATION_OPTIONS,
            key=NAVIGATION_STATE_KEY,
        )