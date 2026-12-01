from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class CategoryDemandView(BaseModel):
    category: str
    weight: float
    postings: int
    trend: str
    top_skills: list[str]


class MarketOverviewResponse(BaseModel):
    available: bool
    stale: bool
    updated_at: datetime | None = None
    age_days: float | None = None
    posting_count: int = 0
    window_days: int | None = None
    sources: list[str] = []
    categories: list[CategoryDemandView] = []
