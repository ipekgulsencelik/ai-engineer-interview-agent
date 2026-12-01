"""Verified candidate identity for ephemeral candidate-data operations.

This module is the single authentication primitive shared by interview
ownership, candidate routes and the pre-body ASGI gate. It does NOT infer
identity from headers other than the trusted API bearer credential and does
not authorize access to persisted candidate resources without owner checks.
"""

from __future__ import annotations

from typing import Annotated, TypeAlias

from fastapi import Depends, HTTPException, Request, status

from src.api.app_state import get_service_container
from src.application.security.interview_ownership import VerifiedInterviewPrincipal
from src.infrastructure.containers.service_container import ServiceContainer
from src.infrastructure.security.interview_token_verifier import (
    InterviewAuthenticationError,
)

ContainerDependency: TypeAlias = Annotated[
    ServiceContainer, Depends(get_service_container)
]


def authenticate_candidate(
    request: Request, container: ServiceContainer
) -> VerifiedInterviewPrincipal | None:
    """Verify once at the trust boundary; local demos may be unauthenticated."""
    if not container.interview_auth_enabled:
        return None  # The production composition root forbids this mode.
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
        return container.interview_token_verifier.authenticate(token)
    except InterviewAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired credential.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_candidate_identity(
    request: Request, container: ContainerDependency
) -> VerifiedInterviewPrincipal | None:
    """FastAPI rechecks authorization after the early ASGI body gate."""
    return authenticate_candidate(request, container)
