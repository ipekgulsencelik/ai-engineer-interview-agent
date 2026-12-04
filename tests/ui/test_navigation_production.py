"""Production hides pages whose API routes it denies."""

from __future__ import annotations

from src.ui.constants.navigation import NAVIGATION_OPTIONS, navigation_options
from src.ui.enums.navigation_page import NavigationPage


def test_production_hides_cv_and_benchmark() -> None:
    assert navigation_options(production=False) == NAVIGATION_OPTIONS
    assert navigation_options(production=True) == [NavigationPage.INTERVIEW, NavigationPage.PROGRESS]
