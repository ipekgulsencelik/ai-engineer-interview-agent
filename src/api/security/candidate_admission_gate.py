"""Pre-body, principal-scoped admission for costly candidate operations.

Production's deny-by-default ASGI middleware remains outermost. The
candidate API itself does NOT become production-public through this guard.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import TypeVar

import anyio
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from src.api.app_state import get_service_container
from src.api.security.candidate_body_gate import effective_route_path
from src.api.security.candidate_identity import authenticate_candidate
from src.application.security.candidate_admission import (
    CandidateAdmissionExceeded,
    CandidateAdmissionLease,
    CandidateAdmissionService,
    CandidateAdmissionUnavailable,
    CandidateOperation,
)

_WORKLOAD_ROUTES = {
    ("POST", "/api/v1/cv/analyze"): CandidateOperation.CV,
    ("POST", "/api/v1/evaluations"): CandidateOperation.EVALUATION,
    ("POST", "/api/v1/retrieval/next-question"): CandidateOperation.RETRIEVAL,
    ("POST", "/api/v1/voice/transcriptions"): CandidateOperation.VOICE_TRANSCRIPTION,
}
# GET /api/v1/voice/questions/{question_id}/speech (exact shape only).
_VOICE_SPEECH = re.compile(r"^/api/v1/voice/questions/[^/]+/speech$")


def _workload(method: object, path: str) -> CandidateOperation | None:
    operation = _WORKLOAD_ROUTES.get((method, path))  # type: ignore[arg-type]
    if operation is None and method == "GET" and _VOICE_SPEECH.fullmatch(path):
        return CandidateOperation.VOICE_SPEECH
    return operation


_ResultT = TypeVar("_ResultT")


async def _drain_protected_task(pending: asyncio.Task[_ResultT]) -> _ResultT:
    """Keep a child task alive through repeated direct HTTP-task cancellations.

    AnyIO shielding covers its outer CancelScopes; asyncio.shield prevents
    each direct Task.cancel() on the caller from cancelling the child.
    A repeat cancellation interrupts only the current wait, never the child
    or the obligation to drain it before freeing its resource lease.
    """
    while not pending.done():
        try:
            with anyio.CancelScope(shield=True):
                return await asyncio.shield(pending)
        except asyncio.CancelledError:
            if pending.cancelled():
                raise
            # A second (or later) direct Task.cancel must not abandon work.
    return pending.result()


async def _release_lease_cancellation_safe(
    admission: CandidateAdmissionService,
    lease: CandidateAdmissionLease,
) -> None:
    """Do not abandon SQLite cleanup even under repeated task cancellation."""

    async def release() -> None:
        with anyio.CancelScope(shield=True):
            await run_in_threadpool(admission.release, lease)

    await _drain_protected_task(asyncio.create_task(release()))


async def _acquire_cancellation_safe(
    work: Callable[
        [], tuple[CandidateAdmissionService, CandidateAdmissionLease]
    ],
) -> tuple[CandidateAdmissionService, CandidateAdmissionLease]:
    """Recover a lease committed by a worker after HTTP cancellation."""

    async def run() -> tuple[
        CandidateAdmissionService, CandidateAdmissionLease
    ]:
        with anyio.CancelScope(shield=True):
            return await run_in_threadpool(work)

    pending = asyncio.create_task(run())
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        try:
            admission, lease = await _drain_protected_task(pending)
        except Exception:
            # No successful admission result exists to release.
            pass
        else:
            await _release_lease_cancellation_safe(admission, lease)
        raise


async def _run_downstream_until_finished(
    app: ASGIApp, scope: Scope, receive: Receive, send: Send
) -> None:
    """Do not release a quota slot while a cancelled HTTP worker still runs."""

    async def run() -> None:
        with anyio.CancelScope(shield=True):
            await app(scope, receive, send)

    pending = asyncio.create_task(run())
    try:
        await asyncio.shield(pending)
    except asyncio.CancelledError:
        try:
            await _drain_protected_task(pending)
        except Exception:
            # HTTP caller is already cancelled. Preserve that cancellation
            # once the actual downstream worker is no longer active.
            pass
        raise


class CandidateAdmissionMiddleware:
    """Reject excess work before multipart, JSON parsing or model execution."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        operation = _workload(scope.get("method"), effective_route_path(scope))
        if operation is None:
            await self._app(scope, receive, send)
            return

        request = Request(scope)
        container = get_service_container(request)
        if not container.candidate_admission_enabled:
            await self._app(scope, receive, send)
            return

        try:
            principal = authenticate_candidate(request, container)
            if principal is None:
                raise CandidateAdmissionUnavailable("Verified identity required")

            def acquire_lease() -> tuple[
                CandidateAdmissionService, CandidateAdmissionLease
            ]:
                # Initialize the SQLite adapter in a worker as well: first
                # connection, WAL setup and schema checks may touch disk.
                admission = container.candidate_admission
                return admission, admission.admit(
                    principal=principal, operation=operation
                )

            admission, lease = await _acquire_cancellation_safe(acquire_lease)
        except HTTPException as exc:
            await JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers=exc.headers,
            )(scope, receive, send)
            return
        except CandidateAdmissionExceeded as exc:
            await JSONResponse(
                {"detail": "Candidate request limit exceeded."},
                status_code=429,
                headers={"Retry-After": str(exc.retry_after_seconds)},
            )(scope, receive, send)
            return
        except CandidateAdmissionUnavailable:
            await JSONResponse(
                {"detail": "Candidate admission unavailable."},
                status_code=503,
                headers={"Retry-After": "5"},
            )(scope, receive, send)
            return

        try:
            await _run_downstream_until_finished(
                self._app, scope, receive, send
            )
        finally:
            # Releasing after the protected downstream task completes means a
            # cancelled HTTP request cannot release a busy CV/LLM worker early.
            await _release_lease_cancellation_safe(admission, lease)
