"""Production HTTP exposure boundary.

Interview owner authorization is implemented only for the session API.
Other endpoints (including CV analysis and standalone evaluations) are NOT
per-user authorized. Deny their entire surface in production, including
unknown/future routes, until dedicated authorization and ownership exist.

This is a *complement* to the interview authentication and ownership checks,
not a replacement. It is applied as ASGI middleware at the composition root.
"""

from __future__ import annotations

import re

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from src.config.environment import is_production_environment
from src.config.settings import settings

# Only the verified session-owner API introduced in Phase 4.1 may be exposed
# in production. Use exact method/path matching, not prefix matching, to
# avoid accidentally exposing a new unprotected /interview/* endpoint.
_SESSION_ID = r"[A-Za-z0-9_-]{1,128}"
_OWNER_SESSION = re.compile(
    rf"^/api/v1/interview/sessions/{_SESSION_ID}$"
)
_OWNER_REPORT = re.compile(
    rf"^/api/v1/interview/sessions/{_SESSION_ID}/report$"
)
_OWNER_ANSWERS = re.compile(
    rf"^/api/v1/interview/sessions/{_SESSION_ID}/answers$"
)
# Phase 4 history: read-only, scoped to the verified principal by the
# ownership repository (never lists another owner's or tenant's sessions).
_OWNER_HISTORY = frozenset(
    {
        "/api/v1/interview/sessions",
        "/api/v1/interview/progress",
        "/api/v1/interview/reviews",
    }
)


def production_route_allowed(method: str, path: str) -> bool:
    """Explicitly-reviewed public HTTP entrypoints for secure deployments."""
    if method == "GET" and path == "/api/v1/health/":
        return True
    if method == "POST" and path == "/api/v1/interview/sessions":
        return True
    if method == "GET" and path in _OWNER_HISTORY:
        return True
    if method == "GET" and _OWNER_REPORT.fullmatch(path):
        return True
    if method in {"GET", "DELETE"} and _OWNER_SESSION.fullmatch(path):
        return True
    return bool(method == "POST" and _OWNER_ANSWERS.fullmatch(path))


class ProductionExposureBoundaryMiddleware:
    """ASGI-level fail-closed guard, without BaseHTTPMiddleware body buffering."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        production = is_production_environment(settings.ENV)
        if scope["type"] == "websocket" and production:
            # A future websocket route must not bypass the HTTP allowlist.
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        if production:
            method = scope.get("method")
            path = scope.get("path")
            if (
                not isinstance(method, str)
                or not isinstance(path, str)
                or not production_route_allowed(method, path)
            ):
                # Non-enumerating and independent of credentials. No parsing,
                # DB lookup, PDF extraction or LLM call can occur downstream.
                await JSONResponse(
                    {"detail": "Not Found"}, status_code=404
                )(scope, receive, send)
                return
        await self._app(scope, receive, send)
