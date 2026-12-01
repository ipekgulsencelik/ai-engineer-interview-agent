from __future__ import annotations

from typing import Annotated, TypeAlias

from fastapi import Depends

from src.api.app_state import get_service_container
from src.application.graph.interview_graph import InterviewGraphRunner
from src.infrastructure.persistence.app_database import InterviewOwnership
from src.infrastructure.containers.service_container import ServiceContainer

ServiceContainerDependency: TypeAlias = Annotated[
    ServiceContainer,
    Depends(get_service_container),
]


def get_interview_graph(container: ServiceContainerDependency) -> InterviewGraphRunner:
    return container.interview_graph


InterviewGraphDependency: TypeAlias = Annotated[
    InterviewGraphRunner,
    Depends(get_interview_graph),
]


def get_market_source(container: ServiceContainerDependency) -> str:
    """'job_postings' when JobIntel weights are loaded, else the bank priors."""
    has_data = container.market_weights.snapshot() is not None
    return "job_postings" if has_data else "question_bank_prior"


MarketSourceDependency: TypeAlias = Annotated[str, Depends(get_market_source)]


def get_interview_ownership(container: ServiceContainerDependency) -> InterviewOwnership:
    return container.interview_ownership


InterviewOwnershipDependency: TypeAlias = Annotated[
    InterviewOwnership,
    Depends(get_interview_ownership),
]
