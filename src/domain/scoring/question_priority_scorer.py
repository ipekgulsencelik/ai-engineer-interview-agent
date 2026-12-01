"""Question priority formula (DECISIONS.md, decision 8).

    final = market_weight x 0.50 + cv_gap x 0.35 + level_fit x 0.15

- market_weight: the question's market relevance in [0, 1]: the share of
  recent job postings asking for its category (JobIntel), or the bank's
  per-category prior when there is no question_weights.json.
- cv_gap: 1.0 when the question's category is missing from (or weak in) the
  candidate's CV, 0.0 when the CV covers it, 0.5 when there is no CV signal.
- level_fit: 1.0 same level, 0.5 adjacent level, 0.0 two levels apart.

Diversity and repetition are not weights: the interview service enforces them
as hard rules (no repeated question, every category before any repeats) and
only then ranks the remaining candidates with this formula. The current level
is also applied as a filter first, so level_fit mostly matters when the
current level runs out of unasked questions.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.entities.question import Question
from src.domain.enums.level import Level
from src.domain.scoring.scoring_context import ScoringContext
from src.domain.skills.skill_taxonomy import categorize_skills

MARKET_WEIGHT = 0.50
CV_GAP_WEIGHT = 0.35
LEVEL_WEIGHT = 0.15

NO_CV_SIGNAL_GAP = 0.5
LEVEL_ORDER = (Level.JR, Level.MID, Level.SENIOR)
LEVEL_FIT_BY_DISTANCE = {0: 1.0, 1: 0.5, 2: 0.0}


@dataclass(frozen=True, slots=True)
class PriorityBreakdown:
    market: float
    cv_gap: float
    level_fit: float

    @property
    def final_score(self) -> float:
        return round(
            MARKET_WEIGHT * self.market
            + CV_GAP_WEIGHT * self.cv_gap
            + LEVEL_WEIGHT * self.level_fit,
            4,
        )


class QuestionPriorityScorer:
    """Scores a question for the current interview context (decision 8)."""

    def score(self, *, question: Question, context: ScoringContext) -> PriorityBreakdown:
        return PriorityBreakdown(
            market=min(max(float(question.market_weight), 0.0), 1.0),
            cv_gap=self.cv_gap(question=question, context=context),
            level_fit=self.level_fit(question=question, context=context),
        )

    @staticmethod
    def cv_gap(*, question: Question, context: ScoringContext) -> float:
        category = str(question.category)
        flagged = {area.strip().lower() for area in context.weak_areas}
        if category in flagged:
            return 1.0
        if not context.cv_skills:
            return NO_CV_SIGNAL_GAP if not flagged else 0.0
        covered = {str(c) for c in categorize_skills(context.cv_skills)}
        return 0.0 if category in covered else 1.0

    @staticmethod
    def level_fit(*, question: Question, context: ScoringContext) -> float:
        current = Level(str(context.current_level))
        distance = abs(LEVEL_ORDER.index(question.level) - LEVEL_ORDER.index(current))
        return LEVEL_FIT_BY_DISTANCE[distance]
