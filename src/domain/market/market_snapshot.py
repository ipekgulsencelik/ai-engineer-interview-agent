"""JobIntel domain models: job postings in, market demand per category out."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum


class Trend(StrEnum):
    UP = "up"
    STABLE = "stable"
    DOWN = "down"
    NEW = "new"  # no previous snapshot to compare with


@dataclass(frozen=True, slots=True)
class JobPosting:
    title: str
    description: str
    posted_on: date | None = None
    source: str = "manual"
    url: str | None = None

    def __post_init__(self) -> None:
        if not self.title.strip() and not self.description.strip():
            raise ValueError("A job posting needs a title or a description.")


@dataclass(frozen=True, slots=True)
class CategoryDemand:
    category: str
    # Share of analysed postings that ask for this category, 0..1. Used as the
    # question bank's market_weight for the category.
    mention_rate: float
    postings: int
    trend: Trend = Trend.NEW
    previous_rate: float | None = None
    top_skills: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    updated_at: datetime
    posting_count: int
    window_days: int
    sources: tuple[str, ...]
    categories: tuple[CategoryDemand, ...] = field(default_factory=tuple)

    def demand(self, category: str) -> CategoryDemand | None:
        return next((c for c in self.categories if c.category == category), None)

    def weights(self) -> dict[str, float]:
        return {c.category: c.mention_rate for c in self.categories}

    def ranked_categories(self) -> tuple[str, ...]:
        return tuple(
            c.category
            for c in sorted(self.categories, key=lambda c: (-c.mention_rate, c.category))
        )

    def age_days(self, now: datetime) -> float:
        return (now - self.updated_at).total_seconds() / 86400
