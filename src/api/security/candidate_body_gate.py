"""Authenticate candidate-data API requests before multipart/body parsing.

FastAPI resolves request bodies before endpoint Depends(). This middleware
blocks unverified CV/answer/retrieval requests at the ASGI boundary, with no
JSON parsing, temporary PDF creation, model call or service resolution.
The production allowlist middleware still runs before this guard, keeping
unowned candidate endpoints inaccessible in production.
"""

from __future__ import annotations

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from src.api.app_state import get_service_container
from src.api.security.bounded_cv_request import (
    CV_HTTP_BODY_MAX_BYTES,
    CVRequestBodyMalformed,
    CVRequestBodyTooLarge,
    open_private_cv_spool,
    replay_spooled_cv_body,
    spool_cv_body,
)
from src.api.security.candidate_identity import authenticate_candidate

MAX_CV_MULTIPART_HTTP_BYTES = CV_HTTP_BODY_MAX_BYTES
_PROTECTED_PREFIXES = (
    "/api/v1/cv",
    "/api/v1/evaluations",
    "/api/v1/retrieval",
    "/api/v1/voice",
)
# Recorded answer audio (voice_service.MAX_AUDIO_BYTES) plus multipart framing.
VOICE_TRANSCRIPTION_PATH = "/api/v1/voice/transcriptions"
MAX_VOICE_MULTIPART_HTTP_BYTES = 11 * 1024 * 1024


def is_candidate_data_route(path: str) -> bool:
    return any(path == base or path.startswith(f"{base}/") for base in _PROTECTED_PREFIXES)


def effective_route_path(scope: Scope) -> str:
    """Use router-relative path even under a reverse-proxy ASGI root_path.

    A non-root path prefix is stripped only at a complete segment boundary.
    Do not naively split `scope['path']` on substrings such as '/interview'.
    """
    raw = scope.get("path", "")
    if not isinstance(raw, str):
        return ""
    root = scope.get("root_path", "")
    if not isinstance(root, str) or not root:
        return raw
    prefix = root.rstrip("/")
    if not prefix:
        return raw
    if raw == prefix:
        return "/"
    if raw.startswith(prefix + "/"):
        return raw[len(prefix):]
    return raw


def _cv_content_length(scope: Scope) -> int | None:
    values = [
        value
        for name, value in scope.get("headers", ())
        if name.lower() == b"content-length"
    ]
    if not values:
        return None
    if len(values) != 1 or not values[0].isascii() or not values[0].isdigit():
        raise ValueError("invalid Content-Length")
    return int(values[0])


class CandidateDataAuthenticationMiddleware:
    """Pre-body guard; never exports candidate claims or tokens to telemetry."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        route_path = effective_route_path(scope)
        if not is_candidate_data_route(route_path):
            await self._app(scope, receive, send)
            return

        request = Request(scope)
        container = get_service_container(request)
        try:
            authenticate_candidate(request, container)
        except HTTPException as exc:
            await JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers=exc.headers,
            )(scope, receive, send)
            return

        is_cv = route_path == "/api/v1/cv" or route_path.startswith("/api/v1/cv/")
        if is_cv or route_path == VOICE_TRANSCRIPTION_PATH:
            limit = MAX_CV_MULTIPART_HTTP_BYTES if is_cv else MAX_VOICE_MULTIPART_HTTP_BYTES
            label = "CV" if is_cv else "Audio"
            try:
                size = _cv_content_length(scope)
            except ValueError:
                await JSONResponse(
                    {"detail": "Invalid upload length."}, status_code=400
                )(scope, receive, send)
                return
            if size is not None and size > limit:
                await JSONResponse(
                    {"detail": f"{label} upload exceeds request size limit."},
                    status_code=413,
                )(scope, receive, send)
                return

            # A declared length can be absent or dishonest. Bound actual
            # ASGI bytes before any multipart parser or worker is invoked.
            spool = open_private_cv_spool()
            try:
                try:
                    body_bytes = await spool_cv_body(receive, spool, max_bytes=limit)
                except CVRequestBodyTooLarge:
                    await JSONResponse(
                        {"detail": f"{label} upload exceeds request size limit."},
                        status_code=413,
                    )(scope, receive, send)
                    return
                except CVRequestBodyMalformed:
                    await JSONResponse(
                        {"detail": f"Invalid {label} upload stream."},
                        status_code=400,
                    )(scope, receive, send)
                    return

                if size is not None and size != body_bytes:
                    await JSONResponse(
                        {"detail": "Invalid upload length."}, status_code=400
                    )(scope, receive, send)
                    return
                await self._app(
                    scope,
                    replay_spooled_cv_body(receive, spool, length=body_bytes),
                    send,
                )
                return
            finally:
                # Cleanup may close/unlink a rolled temporary file. Keep disk
                # operations off the event loop even on errors/cancellation.
                await run_in_threadpool(spool.close)

        await self._app(scope, receive, send)
