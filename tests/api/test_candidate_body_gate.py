"""Pure edge tests for the candidate-data ASGI request guard."""

from __future__ import annotations

from src.api.security.candidate_body_gate import (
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
