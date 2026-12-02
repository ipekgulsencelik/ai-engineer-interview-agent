from __future__ import annotations

from typing import Final

from src.ui.enums.navigation_page import (
    NavigationPage,
)


SIDEBAR_TITLE: Final[str] = (
    "AI Interview Agent"
)

NAVIGATION_LABEL: Final[str] = (
    "Navigation"
)

# Follows the product flow: analyse the CV, then interview on its gaps.
NAVIGATION_OPTIONS: Final[list[NavigationPage]] = [
    NavigationPage.CV_ANALYSIS,
    NavigationPage.INTERVIEW,
    NavigationPage.PROGRESS,
    NavigationPage.BENCHMARK_DASHBOARD,
]

# st.session_state key of the navigation radio.
NAVIGATION_STATE_KEY: Final[str] = "navigation"

# Pages request a page switch by setting this key; the sidebar applies it on
# the next run, before the radio widget is created (a widget's state cannot
# be changed after it has been drawn in the same run).
NAVIGATION_REQUEST_KEY: Final[str] = "navigation_request"
