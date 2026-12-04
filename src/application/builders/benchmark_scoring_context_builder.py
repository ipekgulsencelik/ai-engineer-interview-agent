from __future__ import annotations

from src.domain.enums.level import (
    Level,
)
from src.domain.scoring.scoring_context import (
    ScoringContext,
)


class BenchmarkScoringContextBuilder:
    """
    Benchmark retrieval scoring context builder.
    """

    @staticmethod
    def build() -> ScoringContext:
        # Neutral context: no CV, nothing asked yet, no weak areas.
        return ScoringContext(current_level=Level.MID)