from __future__ import annotations

from typing import Annotated, TypeAlias

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.api.app_state import get_service_container
from src.application.auth.auth_service import InvalidTokenError, User
from src.infrastructure.containers.service_container import ServiceContainer

_bearer = HTTPBearer(auto_error=False, description="Token from /auth/login or /auth/register")


def get_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not signed in.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return credentials.credentials


def get_current_user(
    token: Annotated[str, Depends(get_bearer_token)],
    container: Annotated[ServiceContainer, Depends(get_service_container)],
) -> User:
    try:
        return container.auth_service.authenticate(token)
    except InvalidTokenError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


CurrentUser: TypeAlias = Annotated[User, Depends(get_current_user)]
BearerToken: TypeAlias = Annotated[str, Depends(get_bearer_token)]
