from __future__ import annotations

import streamlit as st

from src.config.settings import settings
from src.ui.components.sidebar import (
    Sidebar,
)
from src.ui.enums.navigation_page import (
    NavigationPage,
)
from src.ui.security.streamlit_interview_auth import (
    logout_interview_user,
    require_interview_login,
)


# Do not render candidate data on any UI page until the trusted OIDC
# session has been checked. API routes are authorized independently.
if not require_interview_login():
    st.stop()

page = Sidebar.render()

if settings.INTERVIEW_AUTH_ENABLED and st.sidebar.button("Sign out"):
    logout_interview_user()
    st.stop()


if page == NavigationPage.INTERVIEW:
    from src.ui.pages.interview_page import InterviewPage

    InterviewPage.render()

elif page == NavigationPage.CV_ANALYSIS:
    from src.ui.pages.cv_analysis_page import CVAnalysisPage

    CVAnalysisPage.render()

elif page == NavigationPage.PROGRESS:
    from src.ui.pages.progress_page import ProgressPage

    ProgressPage.render()

elif page == NavigationPage.BENCHMARK_DASHBOARD:
    from src.ui.pages.benchmark_dashboard_page import BenchmarkDashboardPage

    BenchmarkDashboardPage.render()