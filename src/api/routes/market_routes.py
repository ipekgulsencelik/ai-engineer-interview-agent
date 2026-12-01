from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from src.api.app_state import get_service_container
from src.api.schemas.market_schemas import CategoryDemandView, MarketOverviewResponse
from src.infrastructure.containers.service_container import ServiceContainer

router = APIRouter(prefix="/market", tags=["Market"])


@router.get("", response_model=MarketOverviewResponse)
def market_overview(
    container: Annotated[ServiceContainer, Depends(get_service_container)],
) -> MarketOverviewResponse:
    """Latest JobIntel demand per category, highest first.

    `stale` is true when there is no data or it is older than 7 days; the
    interview then still runs, on the question bank's prior weights or the
    old snapshot.
    """
    provider = container.market_weights
    snapshot = provider.snapshot()
    if snapshot is None:
        return MarketOverviewResponse(available=False, stale=True)

    now = datetime.now(UTC)
    return MarketOverviewResponse(
        available=True,
        stale=provider.is_stale(now),
        updated_at=snapshot.updated_at,
        age_days=round(snapshot.age_days(now), 1),
        posting_count=snapshot.posting_count,
        window_days=snapshot.window_days,
        sources=list(snapshot.sources),
        categories=[
            CategoryDemandView(
                category=demand.category,
                weight=demand.mention_rate,
                postings=demand.postings,
                trend=str(demand.trend),
                top_skills=list(demand.top_skills),
            )
            for category in snapshot.ranked_categories()
            if (demand := snapshot.demand(category)) is not None
        ],
    )
