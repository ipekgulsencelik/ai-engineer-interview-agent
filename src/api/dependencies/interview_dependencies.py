from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from typing import Annotated, ContextManager, TypeAlias

from fastapi import Depends, HTTPException, Request, status

from src.api.app_state import get_service_container
from src.api.security.candidate_identity import authenticate_candidate
from src.application.graph.interview_graph import InterviewGraphRunner
from src.application.security.interview_ownership import (
    InterviewAccessDenied,
    InterviewOwnershipService,
    VerifiedInterviewPrincipal,
)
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


@dataclass(frozen=True, slots=True)
class InterviewAccessContext:
    """Local demo bypass or verified-identity ownership guard."""

    principal: VerifiedInterviewPrincipal | None
    ownership: InterviewOwnershipService | None

    def operation(self) -> ContextManager[None]:
        if self.ownership is None:
            return nullcontext()
        return self.ownership.operation()

    def bind(self, session_id: str) -> None:
        if self.principal is not None and self.ownership is not None:
            self.ownership.bind_new(session_id=session_id, principal=self.principal)

    def require(self, session_id: str) -> None:
        if self.principal is None or self.ownership is None:
            return  # Explicitly disabled in local development mode only.
        try:
            self.ownership.assert_owner(
                session_id=session_id, principal=self.principal
            )
        except InterviewAccessDenied as exc:
            # Do not distinguish missing sessions from other tenants/users.
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Interview session not found.",
            ) from exc


    def owned_sessions(self, *, limit: int) -> tuple[tuple[str, int], ...]:
        """The signed-in owner's interviews. History is never offered in the
        unauthenticated local demo: without an identity there is no owner to
        scope it to, and listing every interview would expose other people's."""
        if self.principal is None or self.ownership is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Interview history requires sign-in.",
            )
        return self.ownership.owned_sessions(principal=self.principal, limit=limit)


def get_interview_access(
    request: Request,
    container: ServiceContainerDependency,
) -> InterviewAccessContext:
    """Verify bearer before any session lookup or answer evaluation."""
    principal = authenticate_candidate(request, container)
    return InterviewAccessContext(
        principal=principal,
        ownership=container.interview_ownership if principal is not None else None,
    )


InterviewAccessDependency: TypeAlias = Annotated[
    InterviewAccessContext,
    Depends(get_interview_access),
]
