"""End-of-interview report: radar data, market alignment, development plan."""

from __future__ import annotations

from src.application.services.interview_report import (
    PASS_SCORE,
    PLAN_SIZE,
    MarketDemand,
    build_report,
)
from src.application.services.interview_session_service import InterviewSession
from src.domain.metadata.evaluation_metadata import EvaluationMetadata
from src.domain.results.evaluation_result import EvaluationResult
from tests.application.services.test_interview_session_service import make_service

CATEGORIES = (
    "llm_fundamentals",
    "prompt_engineering",
    "rag",
    "vector_databases",
    "langchain_agents",
    "mlops",
    "evaluation",
    "fine_tuning",
)
PRIOR = {c: MarketDemand(weight=w) for c, w in zip(CATEGORIES, (0.8, 0.7, 0.9, 0.75, 0.9, 0.65, 0.7, 0.5))}


class KeyedEvaluator:
    """Scores and gaps per category, as an evaluator would report them."""

    def __init__(self, by_category: dict[str, tuple[float, tuple[str, ...]]], default: float = 6.0):
        self.by_category = by_category
        self.default = default

    def evaluate(self, *, question, answer):
        score, missing = self.by_category.get(str(question.category), (self.default, ()))
        return EvaluationResult(
            score=score,
            feedback="f",
            metadata=EvaluationMetadata(
                missing_keywords=missing,
                follow_up_question=f"Follow-up on {question.category}?",
            ),
        )


def interview(by_category, *, questions: int = 8, default: float = 6.0) -> InterviewSession:
    service = make_service([])
    service.evaluator = KeyedEvaluator(by_category, default)  # type: ignore[assignment]
    session = service.start_session(starting_level="MID", max_questions=questions)
    for _ in range(questions):
        session, _q = service.next_question(session)
        session = service.submit_answer(session, answer="an answer").session
    return session


def test_radar_has_every_category_and_scores_what_was_asked() -> None:
    session = interview({"rag": (3.0, ("reranking", "chunking"))}, questions=3)

    report = build_report(session, market=PRIOR, categories=CATEGORIES)

    assert [r.category for r in report.categories] == list(CATEGORIES)
    asked = [r for r in report.categories if r.answered]
    assert len(asked) == 3 and all(r.average_score is not None for r in asked)
    assert all(r.average_score is None for r in report.categories if not r.answered)


def test_market_alignment_weights_scores_by_demand() -> None:
    session = interview({c: (10.0 if c == "rag" else 5.0, ()) for c in CATEGORIES})
    covered = {r.category: r for r in build_report(session, market=PRIOR).categories}

    report = build_report(session, market=PRIOR)

    expected = sum(r.market_weight * r.average_score for r in covered.values()) / sum(
        r.market_weight for r in covered.values()
    )
    assert report.market_alignment == round(expected * 10, 1)
    assert report.market_coverage == 1.0  # all 8 categories asked


def test_coverage_reports_the_untested_share_of_demand() -> None:
    session = interview({}, questions=2, default=9.0)
    report = build_report(session, market=PRIOR, categories=CATEGORIES)

    asked_weight = sum(r.market_weight for r in report.categories if r.answered)
    assert report.market_coverage == round(asked_weight / sum(d.weight for d in PRIOR.values()), 3)
    assert report.market_alignment == 90.0


def test_plan_ranks_by_demand_times_gap_with_what_to_study() -> None:
    session = interview(
        {
            "rag": (4.0, ("reranking", "chunking", "reranking")),
            "fine_tuning": (2.0, ("lora",)),
            "llm_fundamentals": (9.0, ()),
        },
        default=8.0,
    )
    market = {**PRIOR, "rag": MarketDemand(weight=0.9, top_skills=("langgraph", "ragas"))}

    report = build_report(session, market=market, previous_scores={"rag": 6.0})

    first = report.plan[0]
    # rag: 0.9 x 0.6 = 0.54 beats fine_tuning: 0.5 x 0.8 = 0.40
    assert [p.category for p in report.plan] == ["rag", "fine_tuning"]
    assert first.kind == "weak" and first.priority == 0.54
    assert first.study_keywords[0] == "reranking"
    assert first.market_skills == ("langgraph", "ragas")
    assert first.previous_score == 6.0
    assert first.follow_up_questions == ("Follow-up on rag?",)
    assert "llm_fundamentals" in report.strengths


def test_untested_high_demand_areas_enter_the_plan() -> None:
    session = interview({}, questions=1, default=9.0)

    report = build_report(session, market=PRIOR, categories=CATEGORIES)

    assert len(report.plan) == PLAN_SIZE
    assert all(p.kind == "untested" and p.score is None for p in report.plan)
    weights = [p.market_weight for p in report.plan]
    assert weights == sorted(weights, reverse=True)


def test_trend_against_previous_interviews() -> None:
    session = interview({c: (8.0, ()) for c in CATEGORIES})

    report = build_report(session, market=PRIOR, previous_scores={"rag": 5.0})

    rag = next(r for r in report.categories if r.category == "rag")
    assert rag.change == 3.0
    assert all(r.change is None for r in report.categories if r.category != "rag")
    assert report.plan == ()  # everything >= PASS_SCORE
    assert PASS_SCORE <= 8.0


def test_empty_interview() -> None:
    session = make_service([]).start_session(max_questions=3)

    report = build_report(session, market=PRIOR, categories=CATEGORIES)

    assert report.overall_score is None and report.market_alignment is None
    assert report.market_coverage == 0.0 and report.strengths == ()
