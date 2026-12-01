from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from typing import Annotated, ContextManager, TypeAlias

from fastapi import Depends, HTTPException, Request, status

from src.api.app_state import get_service_container
from src.application.graph.interview_graph import InterviewGraphRunner
from src.application.security.interview_ownership import (
    InterviewAccessDenied,
    InterviewOwnershipService,
    VerifiedInterviewPrincipal,
)
from src.infrastructure.containers.service_container import ServiceContainer
from src.infrastructure.security.interview_token_verifier import (
    InterviewAuthenticationError,
)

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


def get_interview_access(
    request: Request,
    container: ServiceContainerDependency,
) -> InterviewAccessContext:
    """Verify bearer before any session lookup or answer evaluation."""
    if not container.interview_auth_enabled:
        return InterviewAccessContext(principal=None, ownership=None)
    values = request.headers.getlist("authorization")
    if len(values) != 1:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    scheme, separator, token = values[0].partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not token
        or token.strip() != token
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        principal = container.interview_token_verifier.authenticate(token)
    except InterviewAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired credential.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    return InterviewAccessContext(
        principal=principal, ownership=container.interview_ownership
    )


InterviewAccessDependency: TypeAlias = Annotated[
    InterviewAccessContext,
    Depends(get_interview_access),
]
