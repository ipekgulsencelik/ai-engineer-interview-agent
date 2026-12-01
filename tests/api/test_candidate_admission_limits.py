"""Atomic owner/tenant quotas and pre-body ASGI admission regression tests."""

from __future__ import annotations

import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace

import anyio
import pytest

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.security.candidate_admission_gate import CandidateAdmissionMiddleware
from src.application.security.candidate_admission import (
    CandidateAdmissionExceeded,
    CandidateAdmissionPolicy,
    CandidateAdmissionService,
    CandidateAdmissionUnavailable,
    CandidateOperation,
)
from src.application.security.interview_ownership import VerifiedInterviewPrincipal
from src.config.settings import settings
from src.infrastructure.containers.service_container import ServiceContainer
from src.infrastructure.persistence.sqlite_candidate_admission_repository import (
    SQLiteCandidateAdmissionRepository,
)
from tests.api.test_interview_ownership_api import KEY, auth

POLICY = CandidateAdmissionPolicy(
    user_inflight=1,
    tenant_inflight=2,
    user_per_window=2,
    tenant_per_window=3,
    window_seconds=60,
    lease_seconds=10,
)


def principal(subject: str = "alice", tenant: str = "org-a") -> VerifiedInterviewPrincipal:
    return VerifiedInterviewPrincipal(
        issuer="interview-agent-local", tenant_id=tenant, subject_id=subject
    )


def service(path: Path, now: dict[str, int]) -> CandidateAdmissionService:
    repo = SQLiteCandidateAdmissionRepository(
        path, clock=lambda: now["value"]
    )
    return CandidateAdmissionService(
        repo, policies={CandidateOperation.CV: POLICY}
    )


def test_user_inflight_and_window_quota_survive_release_and_restart(
    tmp_path: Path,
) -> None:
    now = {"value": 1_000}
    path = tmp_path / "quota.sqlite"
    first = service(path, now)
    second = service(path, now)
    a = first.admit(principal=principal(), operation=CandidateOperation.CV)
    with pytest.raises(CandidateAdmissionExceeded) as blocked:
        second.admit(principal=principal(), operation=CandidateOperation.CV)
    assert blocked.value.retry_after_seconds == 1
    first.release(a)
    b = second.admit(principal=principal(), operation=CandidateOperation.CV)
    second.release(b)
    with pytest.raises(CandidateAdmissionExceeded) as limited:
        first.admit(principal=principal(), operation=CandidateOperation.CV)
    assert limited.value.retry_after_seconds == 60
    now["value"] += 60
    renewed = first.admit(principal=principal(), operation=CandidateOperation.CV)
    first.release(renewed)


def test_tenant_quota_and_user_isolation(tmp_path: Path) -> None:
    now = {"value": 5_000}
    quotas = service(tmp_path / "shared.sqlite", now)
    alice = quotas.admit(principal=principal("alice"), operation=CandidateOperation.CV)
    bob = quotas.admit(principal=principal("bob"), operation=CandidateOperation.CV)
    with pytest.raises(CandidateAdmissionExceeded):
        quotas.admit(principal=principal("charlie"), operation=CandidateOperation.CV)
    # Same username in another tenant is a different verified subject scope.
    other = quotas.admit(
        principal=principal("alice", "org-b"), operation=CandidateOperation.CV
    )
    quotas.release(alice)
    quotas.release(bob)
    quotas.release(other)
    charlie = quotas.admit(
        principal=principal("charlie"), operation=CandidateOperation.CV
    )
    quotas.release(charlie)
    # Three admissions consumed org-a's rate budget.
    with pytest.raises(CandidateAdmissionExceeded):
        quotas.admit(principal=principal("dana"), operation=CandidateOperation.CV)


def test_expired_lease_recovers_after_crashed_worker(tmp_path: Path) -> None:
    now = {"value": 10_000}
    limits = service(tmp_path / "leases.sqlite", now)
    limits.admit(principal=principal(), operation=CandidateOperation.CV)
    now["value"] += 11
    another = limits.admit(principal=principal(), operation=CandidateOperation.CV)
    limits.release(another)


def test_atomic_acquisition_in_two_workers(tmp_path: Path) -> None:
    now = {"value": 20_000}
    path = tmp_path / "race.sqlite"
    services = (service(path, now), service(path, now))
    ready = Barrier(2)

    def attempt(svc: CandidateAdmissionService) -> bool:
        ready.wait(timeout=5)
        try:
            svc.admit(principal=principal(), operation=CandidateOperation.CV)
        except CandidateAdmissionExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, services))
    assert sorted(results) == [False, True]


def test_quota_store_keeps_only_opaque_hashes(tmp_path: Path) -> None:
    now = {"value": 2_000}
    file = tmp_path / "private.sqlite"
    limits = service(file, now)
    user = principal("sensitive-subject", "sensitive-tenant")
    ticket = limits.admit(principal=user, operation=CandidateOperation.CV)
    limits.release(ticket)
    with sqlite3.connect(file) as conn:
        record = conn.execute(
            "SELECT owner_key, tenant_key FROM candidate_admission_attempts"
        ).fetchone()
    assert record is not None
    assert len(record[0]) == len(record[1]) == 64
    assert "sensitive" not in "".join(record)


def test_unavailable_store_and_unsigned_identity_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(CandidateAdmissionUnavailable):
        SQLiteCandidateAdmissionRepository(":memory:")
    with pytest.raises(CandidateAdmissionUnavailable):
        SQLiteCandidateAdmissionRepository(tmp_path)  # Directory, not a DB.
    limits = service(tmp_path / "valid.sqlite", {"value": 1_000})
    with pytest.raises(CandidateAdmissionUnavailable):
        limits.admit(principal=None, operation=CandidateOperation.CV)  # type: ignore[arg-type]


def _container(tmp_path: Path) -> ServiceContainer:
    container = ServiceContainer(
        use_semantic_retrieval=False,
        interview_auth_enabled=True,
        interview_auth_key=KEY,
        interview_db_path=tmp_path / "interviews.sqlite",
        interview_ownership_db_path=tmp_path / "owners.sqlite",
        candidate_admission_enabled=True,
        candidate_admission_db_path=tmp_path / "admission.sqlite",
    )
    container.candidate_admission = CandidateAdmissionService(
        SQLiteCandidateAdmissionRepository(tmp_path / "admission.sqlite"),
        policies={CandidateOperation.CV: POLICY},
    )
    return container


def _scope(
    container: ServiceContainer, *,
    bearer: str | None = None, root_path: str = ""
) -> dict:
    headers = []
    if bearer is not None:
        headers.append((b"authorization", bearer.encode("ascii")))
    return {
        "type": "http",
        "method": "POST",
        "path": root_path + "/api/v1/cv/analyze",
        "root_path": root_path,
        "headers": headers,
        "query_string": b"",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "app": SimpleNamespace(state=SimpleNamespace(container=container)),
    }


async def _send_request(
    middleware: CandidateAdmissionMiddleware, scope: dict
) -> tuple[list[dict], int]:
    events: list[dict] = []
    reads = 0

    async def receive() -> dict:
        nonlocal reads
        reads += 1
        raise AssertionError("Admission must not read the request body")

    async def send(message: dict) -> None:
        events.append(message)

    await middleware(scope, receive, send)
    return events, reads


def test_prebody_denial_and_quota_response(tmp_path: Path) -> None:
    container = _container(tmp_path)
    called = 0

    async def downstream(scope, receive, send):
        nonlocal called
        called += 1
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    middleware = CandidateAdmissionMiddleware(downstream)
    unauth, reads = asyncio.run(
        _send_request(middleware, _scope(container))
    )
    assert unauth[0]["status"] == 401
    assert reads == 0 and called == 0

    headers = auth()
    verified = _scope(container, bearer=headers["Authorization"], root_path="/proxy")
    for _ in range(2):
        okay, reads = asyncio.run(_send_request(middleware, verified))
        assert okay[0]["status"] == 204
        assert reads == 0
    denied, reads = asyncio.run(_send_request(middleware, verified))
    assert denied[0]["status"] == 429
    assert b"retry-after" in {k.lower() for k, _ in denied[0]["headers"]}
    assert reads == 0 and called == 2


def test_admission_released_after_processing_failure(tmp_path: Path) -> None:
    container = _container(tmp_path)

    async def raises(scope, receive, send):
        raise RuntimeError("CV service failed")

    middleware = CandidateAdmissionMiddleware(raises)
    with pytest.raises(RuntimeError, match="CV service failed"):
        asyncio.run(
            _send_request(
                middleware, _scope(container, bearer=auth()["Authorization"])
            )
        )
    # The lease is not left active; a new request can be admitted.
    okay = _container(tmp_path)
    with sqlite3.connect(tmp_path / "admission.sqlite") as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_admission_leases"
        ).fetchone()[0] == 0
    assert okay.candidate_admission_enabled


def test_admission_config_rejects_unauthenticated_and_inmemory(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="requires verified authentication"):
        ServiceContainer(candidate_admission_enabled=True, interview_auth_enabled=False)
    with pytest.raises(RuntimeError, match="file-backed"):
        ServiceContainer(
            candidate_admission_enabled=True,
            interview_auth_enabled=True,
            interview_auth_key=KEY,
            candidate_admission_db_path=":memory:",
        )



@pytest.mark.parametrize(
    "endpoint",
    ["/api/v1/evaluations", "/api/v1/retrieval/next-question"],
)
def test_json_candidate_endpoints_enforce_quota_before_schema_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, endpoint: str
) -> None:
    monkeypatch.setattr(settings, "ENV", "development")
    container = _container(tmp_path)
    tight = CandidateAdmissionPolicy(1, 2, 1, 3, window_seconds=60)
    container.candidate_admission = CandidateAdmissionService(
        SQLiteCandidateAdmissionRepository(tmp_path / "admission.sqlite"),
        policies={
            CandidateOperation.EVALUATION: tight,
            CandidateOperation.RETRIEVAL: tight,
        },
    )
    with TestClient(create_app(container_factory=lambda: container)) as client:
        unauth = client.post(endpoint, json={})
        assert unauth.status_code == 401
        first = client.post(endpoint, headers=auth(), json={})
        assert first.status_code == 422, first.text
        second = client.post(endpoint, headers=auth(), json={})
        assert second.status_code == 429, second.text
        assert int(second.headers["retry-after"]) > 0


def test_production_denies_candidate_route_before_any_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ENV", "production")
    container = _container(tmp_path)
    with TestClient(create_app(container_factory=lambda: container)) as client:
        response = client.post(
            "/api/v1/cv/analyze", headers=auth(), content=b"%PDF-test"
        )
        assert response.status_code == 404
    with sqlite3.connect(tmp_path / "admission.sqlite") as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_admission_attempts"
        ).fetchone()[0] == 0


def test_admission_store_failure_returns_503_before_body_read(
    tmp_path: Path,
) -> None:
    container = _container(tmp_path)

    class UnavailableRepo:
        def acquire(self, **kwargs):
            raise CandidateAdmissionUnavailable("Storage offline")

        def release(self, *, lease):
            raise AssertionError("No lease was issued")

    container.candidate_admission = CandidateAdmissionService(
        UnavailableRepo()  # type: ignore[arg-type]
    )

    async def forbidden_app(*args):
        raise AssertionError("Fail-closed admission leaked into service")

    response, reads = asyncio.run(
        _send_request(
            CandidateAdmissionMiddleware(forbidden_app),
            _scope(container, bearer=auth()["Authorization"]),
        )
    )
    assert response[0]["status"] == 503
    assert reads == 0



def test_cancellation_during_worker_acquisition_releases_committed_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelled HTTP tasks cannot orphan worker-committed quota leases."""
    container = _container(tmp_path)
    admission = container.candidate_admission
    original_admit = admission.admit
    entered = Event()
    proceed = Event()

    def stalled_admit(*, principal, operation):
        entered.set()
        if not proceed.wait(timeout=5):
            raise AssertionError("Acquisition worker was never released")
        return original_admit(principal=principal, operation=operation)

    monkeypatch.setattr(admission, "admit", stalled_admit)

    async def downstream(*args):
        raise AssertionError("Cancelled request must not process its CV")

    middleware = CandidateAdmissionMiddleware(downstream)
    scope = _scope(container, bearer=auth()["Authorization"])

    async def scenario() -> None:
        pending = asyncio.create_task(_send_request(middleware, scope))
        assert await asyncio.to_thread(entered.wait, 5)
        pending.cancel()
        await asyncio.sleep(0)
        pending.cancel()  # Repeated direct Task.cancel must not kill child work.
        await asyncio.sleep(0)
        proceed.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(pending, timeout=5)

    asyncio.run(scenario())
    with sqlite3.connect(tmp_path / "admission.sqlite") as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_admission_attempts"
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_admission_leases"
        ).fetchone()[0] == 0


def test_cancelled_anyio_scope_shields_downstream_lease_release(
    tmp_path: Path,
) -> None:
    """An outer cancelled AnyIO scope must not cancel SQLite cleanup."""
    container = _container(tmp_path)
    scope = _scope(container, bearer=auth()["Authorization"])

    async def scenario() -> None:
        with anyio.CancelScope() as cancel_scope:
            async def downstream(*args):
                cancel_scope.cancel()
                await anyio.sleep(0)

            middleware = CandidateAdmissionMiddleware(downstream)

            async def receive():
                raise AssertionError("No body read expected")

            async def send(message):
                raise AssertionError("No response should be sent")

            await middleware(scope, receive, send)

    asyncio.run(scenario())
    with sqlite3.connect(tmp_path / "admission.sqlite") as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_admission_leases"
        ).fetchone()[0] == 0


def test_cancelled_http_task_keeps_lease_until_threadpool_worker_finishes(
    tmp_path: Path,
) -> None:
    """Client cancellation cannot admit more work before PDF worker exits."""
    from starlette.concurrency import run_in_threadpool

    container = _container(tmp_path)
    entered = Event()
    proceed = Event()

    def busy_pdf_worker() -> None:
        entered.set()
        if not proceed.wait(timeout=5):
            raise AssertionError("Timed out waiting to release PDF worker")

    async def downstream(*args):
        # Like CV processing, this thread continues after the HTTP task
        # is cancelled directly via asyncio.Task.cancel().
        await run_in_threadpool(busy_pdf_worker)

    middleware = CandidateAdmissionMiddleware(downstream)
    scope = _scope(container, bearer=auth()["Authorization"])

    async def scenario() -> None:
        pending = asyncio.create_task(_send_request(middleware, scope))
        assert await asyncio.to_thread(entered.wait, 5)
        pending.cancel()
        await asyncio.sleep(0)
        pending.cancel()  # Second cancellation must not release the quota.
        await asyncio.sleep(0)
        # The client task was cancelled but the PDF worker is still active.
        # Its quota slot MUST NOT become free before work ends.
        with sqlite3.connect(tmp_path / "admission.sqlite") as conn:
            assert conn.execute(
                "SELECT COUNT(*) FROM candidate_admission_leases"
            ).fetchone()[0] == 1
        proceed.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(pending, timeout=5)

    asyncio.run(scenario())
    with sqlite3.connect(tmp_path / "admission.sqlite") as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_admission_leases"
        ).fetchone()[0] == 0



def test_repeat_cancellation_during_quota_release_keeps_cleanup_alive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container = _container(tmp_path)
    admission = container.candidate_admission
    original_release = admission.release
    release_entered = Event()
    proceed = Event()

    def delayed_release(lease):
        release_entered.set()
        if not proceed.wait(timeout=5):
            raise AssertionError("Quota release worker was not resumed")
        return original_release(lease)

    monkeypatch.setattr(admission, "release", delayed_release)

    async def downstream(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    middleware = CandidateAdmissionMiddleware(downstream)
    scope = _scope(container, bearer=auth()["Authorization"])

    async def scenario() -> None:
        pending = asyncio.create_task(_send_request(middleware, scope))
        assert await asyncio.to_thread(release_entered.wait, 5)
        pending.cancel()
        await asyncio.sleep(0)
        pending.cancel()
        await asyncio.sleep(0)
        proceed.set()
        try:
            await asyncio.wait_for(pending, timeout=5)
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())
    with sqlite3.connect(tmp_path / "admission.sqlite") as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_admission_leases"
        ).fetchone()[0] == 0
