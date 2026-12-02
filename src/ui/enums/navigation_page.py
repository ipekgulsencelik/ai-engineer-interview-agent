from __future__ import annotations

from enum import StrEnum


class NavigationPage(StrEnum):
    """
    Sidebar navigation page options.
    """

    INTERVIEW = "Interview"
    PROGRESS = "My Progress"
    CV_ANALYSIS = "CV Analysis"
    BENCHMARK_DASHBOARD = "Benchmark Dashboard"