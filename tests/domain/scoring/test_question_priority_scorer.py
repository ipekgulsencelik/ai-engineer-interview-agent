"""Decision 8: market 0.50 + cv_gap 0.35 + level 0.15."""

from __future__ import annotations

import pytest

from src.domain.entities.question import Question
from src.domain.enums.level import Level
from src.domain.enums.question_category import QuestionCategory
from src.domain.enums.question_type import QuestionType
from src.domain.scoring.question_priority_scorer import (
    CV_GAP_WEIGHT,
    LEVEL_WEIGHT,
    MARKET_WEIGHT,
    QuestionPriorityScorer,
)
from src.domain.scoring.scoring_context import ScoringContext

scorer = QuestionPriorityScorer()


def q(category: str = "rag", level: str = "MID", market: float = 0.8) -> Question:
    return Question(
        id=f"{category}_{level}",
        text="question?",
        category=QuestionCategory(category),
        level=Level(level),
        difficulty={"JR": 1, "MID": 2, "SENIOR": 3}[level],
        question_type=QuestionType.CONCEPTUAL,
        market_weight=market,
    )


def ctx(level: str = "MID", skills=(), gaps=()) -> ScoringContext:
    return ScoringContext(current_level=level, cv_skills=tuple(skills), weak_areas=tuple(gaps))


def test_weights_match_the_decision() -> None:
    assert (MARKET_WEIGHT, CV_GAP_WEIGHT, LEVEL_WEIGHT) == (0.50, 0.35, 0.15)
    assert MARKET_WEIGHT + CV_GAP_WEIGHT + LEVEL_WEIGHT == pytest.approx(1.0)


def test_final_score_is_the_weighted_sum() -> None:
    result = scorer.score(question=q(market=0.8), context=ctx(gaps=["rag"]))

    assert (result.market, result.cv_gap, result.level_fit) == (0.8, 1.0, 1.0)
    assert result.final_score == pytest.approx(0.5 * 0.8 + 0.35 * 1.0 + 0.15 * 1.0)


@pytest.mark.parametrize(
    ("skills", "gaps", "expected"),
    [
        ((), (), 0.5),  # no CV information: neutral
        ((), ("rag",), 1.0),  # flagged as a gap
        ((), ("mlops",), 0.0),  # CV analysed, rag not among the gaps
        (("LangGraph", "Pinecone"), (), 1.0),  # skills given, none map to rag
        (("RAG", "LangChain"), (), 0.0),  # CV covers rag
        (("RAG",), ("rag",), 1.0),  # covered but self-reported weak
    ],
)
def test_cv_gap(skills, gaps, expected) -> None:
    assert scorer.score(question=q("rag"), context=ctx(skills=skills, gaps=gaps)).cv_gap == expected


@pytest.mark.parametrize(
    ("question_level", "current", "expected"),
    [("MID", "MID", 1.0), ("SENIOR", "MID", 0.5), ("JR", "MID", 0.5), ("JR", "SENIOR", 0.0)],
)
def test_level_fit(question_level, current, expected) -> None:
    result = scorer.score(question=q(level=question_level), context=ctx(level=current))
    assert result.level_fit == expected


def test_a_cv_gap_outweighs_any_market_difference() -> None:
    """0.35 for a gap beats the largest market gap in the bank (0.9 vs 0.5)."""
    gap_low_market = scorer.score(question=q("fine_tuning", market=0.5), context=ctx(gaps=["fine_tuning"]))
    covered_high_market = scorer.score(question=q("rag", market=0.9), context=ctx(gaps=["fine_tuning"]))

    assert gap_low_market.final_score > covered_high_market.final_score


def test_without_cv_market_weight_decides() -> None:
    high = scorer.score(question=q("rag", market=0.9), context=ctx())
    low = scorer.score(question=q("fine_tuning", market=0.5), context=ctx())

    assert high.final_score > low.final_score


def test_market_difference_above_point_seven_beats_a_cv_gap() -> None:
    """Live JobIntel weights can span 0..1: 0.50 x (0.95 - 0.15) > 0.35."""
    rare_gap = scorer.score(question=q("fine_tuning", market=0.15), context=ctx(gaps=["fine_tuning"]))
    hot_covered = scorer.score(question=q("rag", market=0.95), context=ctx(gaps=["fine_tuning"]))

    assert hot_covered.final_score > rare_gap.final_score
