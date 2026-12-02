"""End-of-interview report (PROJECT_CONTEXT, Faz 1 step 8).

"Session sonunda kategori bazlı radar chart + piyasa uyum skoru + trend
bazlı gelişim planı üretilir."

- Radar: average score per interview category, None when not asked.
- Market alignment: how well the candidate scores where the market asks,
  as a demand-weighted average of category scores over the categories this
  interview covered, plus how much of the market demand it covered.
- Development plan: the categories to work on first, ranked by
  market demand x score gap, with what to study (missing key points from the
  evaluations, skills the job postings ask for) and the change against the
  candidate's previous interviews when known.

Pure: the caller supplies the session, the market demand per category and,
optionally, previous scores. No storage, clock or network access.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import mean

from src.application.services.interview_session_service import InterviewSession

STRONG_SCORE = 8.0
# Below this a category goes into the plan (same bar as spaced repetition).
PASS_SCORE = 7.0
# A category this interview did not ask counts as half a gap: its demand is
# real, the candidate's level there is unknown.
UNTESTED_GAP = 0.5
PLAN_SIZE = 3
STUDY_KEYWORDS = 5


@dataclass(frozen=True, slots=True)
class MarketDemand:
    weight: float  # share of job postings asking for the category, 0..1
    top_skills: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CategoryResult:
    category: str
    average_score: float | None
    answered: int
    market_weight: float
    previous_score: float | None = None

    @property
    def change(self) -> float | None:
        if self.average_score is None or self.previous_score is None:
            return None
        return round(self.average_score - self.previous_score, 2)


@dataclass(frozen=True, slots=True)
class PlanItem:
    category: str
    kind: str  # "weak" (scored below PASS_SCORE) | "untested"
    priority: float
    score: float | None
    market_weight: float
    previous_score: float | None
    study_keywords: tuple[str, ...]
    market_skills: tuple[str, ...]
    follow_up_questions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class InterviewReport:
    categories: tuple[CategoryResult, ...]
    overall_score: float | None
    # 0..100; None when no question was answered.
    market_alignment: float | None
    # Share of total market demand that this interview covered, 0..1.
    market_coverage: float
    strengths: tuple[str, ...]
    plan: tuple[PlanItem, ...]


def build_report(
    session: InterviewSession,
    *,
    market: Mapping[str, MarketDemand],
    previous_scores: Mapping[str, float] | None = None,
    categories: Sequence[str] | None = None,
) -> InterviewReport:
    """Report for one interview.

    `market` must have a demand for every category to chart (JobIntel's share
    of postings, or the question bank's prior when JobIntel has not run).
    `previous_scores` is the latest score per category from the candidate's
    earlier interviews, for the trend; leave it out for anonymous demos.
    """
    previous = previous_scores or {}
    axes = list(categories) if categories is not None else sorted(market)

    scores: dict[str, list[float]] = defaultdict(list)
    missing: dict[str, Counter[str]] = defaultdict(Counter)
    follow_ups: dict[str, list[str]] = defaultdict(list)
    for turn in session.turns:
        category = str(turn.question.category)
        scores[category].append(float(turn.evaluation.score))
        missing[category].update(k.strip().lower() for k in turn.evaluation.metadata.missing_keywords if k.strip())
        follow_up = (turn.evaluation.metadata.follow_up_question or "").strip()
        if follow_up and float(turn.evaluation.score) < PASS_SCORE and follow_up not in follow_ups[category]:
            follow_ups[category].append(follow_up)
    for category in scores:
        if category not in axes:
            axes.append(category)  # asked but unknown to the market data

    results = tuple(
        CategoryResult(
            category=category,
            average_score=round(mean(scores[category]), 2) if scores[category] else None,
            answered=len(scores[category]),
            market_weight=_weight(market, category),
            previous_score=previous.get(category),
        )
        for category in axes
    )

    asked = [r for r in results if r.average_score is not None]
    total_weight = sum(r.market_weight for r in results)
    asked_weight = sum(r.market_weight for r in asked)
    alignment = None
    if asked:
        if asked_weight > 0:
            weighted = sum(r.market_weight * (r.average_score or 0) for r in asked) / asked_weight
        else:
            weighted = mean(r.average_score or 0 for r in asked)
        alignment = round(weighted * 10, 1)

    plan: list[PlanItem] = []
    for result in results:
        if result.average_score is None:
            kind, gap = "untested", UNTESTED_GAP
        elif result.average_score < PASS_SCORE:
            kind, gap = "weak", (10 - result.average_score) / 10
        else:
            continue
        demand = market.get(result.category)
        plan.append(
            PlanItem(
                category=result.category,
                kind=kind,
                priority=round(result.market_weight * gap, 4),
                score=result.average_score,
                market_weight=result.market_weight,
                previous_score=result.previous_score,
                study_keywords=tuple(k for k, _ in missing[result.category].most_common(STUDY_KEYWORDS)),
                market_skills=demand.top_skills[:STUDY_KEYWORDS] if demand else (),
                follow_up_questions=tuple(follow_ups[result.category][:2]),
            )
        )
    # Weak areas before untested ones at equal priority: they are measured.
    plan.sort(key=lambda p: (-p.priority, p.kind != "weak", p.category))

    all_scores = [s for values in scores.values() for s in values]
    return InterviewReport(
        categories=results,
        overall_score=round(mean(all_scores), 2) if all_scores else None,
        market_alignment=alignment,
        market_coverage=round(asked_weight / total_weight, 3) if total_weight > 0 else 0.0,
        strengths=tuple(
            r.category
            for r in sorted(asked, key=lambda r: (-(r.average_score or 0), r.category))
            if (r.average_score or 0) >= STRONG_SCORE
        ),
        plan=tuple(plan[:PLAN_SIZE]),
    )


def _weight(market: Mapping[str, MarketDemand], category: str) -> float:
    demand = market.get(category)
    return max(0.0, min(1.0, demand.weight)) if demand else 0.0
