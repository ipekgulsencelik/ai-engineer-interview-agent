"""Pre-body, principal-scoped admission for costly candidate operations.

Production's deny-by-default ASGI middleware remains outermost. The
candidate API itself does NOT become production-public through this guard.
"""

from __future__ import annotations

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
}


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
        operation = _WORKLOAD_ROUTES.get(
            (scope.get("method"), effective_route_path(scope))
        )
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

            admission, lease = await run_in_threadpool(acquire_lease)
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
            await self._app(scope, receive, send)
        finally:
            # Includes errors and cancelled uploads. Lease expiry also
            # recovers from hard process termination, with a documented TTL.
            await run_in_threadpool(admission.release, lease)
