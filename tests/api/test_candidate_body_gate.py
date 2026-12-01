"""Pure edge tests for the candidate-data ASGI request guard."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from src.api.security.candidate_body_gate import (
    CandidateDataAuthenticationMiddleware,
    effective_route_path,
    MAX_CV_MULTIPART_HTTP_BYTES,
    _cv_content_length,
    is_candidate_data_route,
)


def test_candidate_route_scope_is_exact_not_naive_prefix() -> None:
    for path in (
        "/api/v1/cv/analyze",
        "/api/v1/evaluations",
        "/api/v1/retrieval/next-question",
        "/api/v1/cv/future-feature",
    ):
        assert is_candidate_data_route(path)
    for path in (
        "/api/v1/cv2/analyze",
        "/api/v1/evaluations-public",
        "/api/v1/retrieval-unsafe",
        "/api/v1/interview/sessions",
        "/api/v1/market",
    ):
        assert not is_candidate_data_route(path)


def test_request_content_length_is_bounded_and_untrusted() -> None:
    assert _cv_content_length({"headers": []}) is None
    assert _cv_content_length(
        {"headers": [(b"content-length", str(MAX_CV_MULTIPART_HTTP_BYTES).encode())]}
    ) == MAX_CV_MULTIPART_HTTP_BYTES
    for headers in (
        [(b"content-length", b"invalid")],
        [(b"content-length", b"-123")],
        [(b"content-length", b"12"), (b"content-length", b"12")],
    ):
        try:
            _cv_content_length({"headers": headers})
        except ValueError:
            pass
        else:
            raise AssertionError("invalid Content-Length accepted")


def test_reverse_proxy_root_path_is_normalized_without_prefix_confusion() -> None:
    assert effective_route_path(
        {"path": "/interview/api/v1/cv/analyze", "root_path": "/interview"}
    ) == "/api/v1/cv/analyze"
    assert effective_route_path(
        {"path": "/interview/api/v1/evaluations", "root_path": "/interview/"}
    ) == "/api/v1/evaluations"
    assert effective_route_path(
        {"path": "/interview-like/api/v1/cv/analyze", "root_path": "/interview"}
    ) == "/interview-like/api/v1/cv/analyze"
    assert effective_route_path(
        {"path": "/api/v1/cv/analyze", "root_path": "/interview"}
    ) == "/api/v1/cv/analyze"


def test_prefixed_unauthorized_upload_does_not_read_request_body(
    tmp_path,
) -> None:
    from src.infrastructure.containers.service_container import ServiceContainer
    from tests.api.test_interview_ownership_api import KEY

    container = ServiceContainer(
        use_semantic_retrieval=False,
        interview_auth_enabled=True,
        interview_auth_key=KEY,
        interview_ownership_db_path=tmp_path / "owners.sqlite",
        interview_db_path=tmp_path / "interviews.sqlite",
    )
    events: list[dict] = []

    async def forbidden_receive() -> dict:
        raise AssertionError("Request body was read before authorization")

    async def send(message: dict) -> None:
        events.append(message)

    async def forbidden_app(*args) -> None:
        raise AssertionError("Unverified upload passed the ASGI gate")

    middleware = CandidateDataAuthenticationMiddleware(forbidden_app)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "path": "/interview/api/v1/cv/analyze",
        "root_path": "/interview",
        "headers": [],
        "query_string": b"",
        "app": SimpleNamespace(state=SimpleNamespace(container=container)),
    }
    asyncio.run(middleware(scope, forbidden_receive, send))
    assert events[0]["type"] == "http.response.start"
    assert events[0]["status"] == 401
