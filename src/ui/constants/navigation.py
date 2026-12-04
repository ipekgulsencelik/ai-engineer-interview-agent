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

# Pages whose API routes production denies (CV upload, local benchmark tool;
# docs/production-api-exposure.md), so they are not offered there.
PRODUCTION_HIDDEN_PAGES: Final[frozenset[NavigationPage]] = frozenset(
    {NavigationPage.CV_ANALYSIS, NavigationPage.BENCHMARK_DASHBOARD}
)


def navigation_options(*, production: bool) -> list[NavigationPage]:
    if not production:
        return list(NAVIGATION_OPTIONS)
    return [page for page in NAVIGATION_OPTIONS if page not in PRODUCTION_HIDDEN_PAGES]

# st.session_state key of the navigation radio.
NAVIGATION_STATE_KEY: Final[str] = "navigation"

# Pages request a page switch by setting this key; the sidebar applies it on
# the next run, before the radio widget is created (a widget's state cannot
# be changed after it has been drawn in the same run).
NAVIGATION_REQUEST_KEY: Final[str] = "navigation_request"
