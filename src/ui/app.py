from __future__ import annotations

import streamlit as st

from src.ui.auth_state import current_user, sign_out
from src.ui.exceptions.api_client_error import APIUnauthorizedError

if current_user() is None:
    from src.ui.pages.login_page import LoginPage

    LoginPage.render()
    st.stop()

from src.ui.components.sidebar import Sidebar  # noqa: E402
from src.ui.enums.navigation_page import NavigationPage  # noqa: E402

page = Sidebar.render()

try:
    if page == NavigationPage.INTERVIEW:
        from src.ui.pages.interview_page import InterviewPage

        InterviewPage.render()

    elif page == NavigationPage.CV_ANALYSIS:
        from src.ui.pages.cv_analysis_page import CVAnalysisPage

        CVAnalysisPage.render()

    elif page == NavigationPage.BENCHMARK_DASHBOARD:
        from src.ui.pages.benchmark_dashboard_page import BenchmarkDashboardPage

        BenchmarkDashboardPage.render()
except APIUnauthorizedError:
    # Token expired or revoked: back to the sign-in screen. The interview id
    # stays in the URL, so the interview resumes after signing in again.
    sign_out()
    st.rerun()
