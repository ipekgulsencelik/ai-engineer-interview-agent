from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from src.api.app_state import get_service_container
from src.api.dependencies.auth_dependencies import BearerToken, CurrentUser
from src.application.auth.auth_service import (
    AccountLockedError,
    AuthError,
    IssuedToken,
    UsernameTakenError,
)
from src.infrastructure.containers.service_container import ServiceContainer

router = APIRouter(prefix="/auth", tags=["Auth"])
Container = Annotated[ServiceContainer, Depends(get_service_container)]


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserView(BaseModel):
    id: str
    username: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserView


def _token_response(issued: IssuedToken) -> TokenResponse:
    return TokenResponse(
        access_token=issued.token,
        expires_at=issued.expires_at,
        user=UserView(id=issued.user.id, username=issued.user.username, created_at=issued.user.created_at),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: Credentials, container: Container) -> TokenResponse:
    try:
        return _token_response(container.auth_service.register(username=body.username, password=body.password))
    except UsernameTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/login", response_model=TokenResponse)
def login(body: Credentials, container: Container) -> TokenResponse:
    try:
        return _token_response(container.auth_service.login(username=body.username, password=body.password))
    except AccountLockedError as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
    except AuthError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, str(exc), headers={"WWW-Authenticate": "Bearer"}
        ) from exc


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(token: BearerToken, container: Container) -> Response:
    container.auth_service.logout(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserView)
def me(user: CurrentUser) -> UserView:
    return UserView(id=user.id, username=user.username, created_at=user.created_at)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(user: CurrentUser, container: Container) -> Response:
    """Delete the account and every interview (with all answers) it owns."""
    graph = container.interview_graph
    for session_id, _ in container.interview_ownership.interviews_of(user.id):
        graph.delete(session_id)
    container.auth_service.delete_account(user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
