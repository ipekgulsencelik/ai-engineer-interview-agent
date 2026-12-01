"""Candidate CV, evaluation and retrieval require API-side signed identity."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.config.settings import settings
from src.infrastructure.containers.service_container import ServiceContainer
from tests.api.test_interview_ownership_api import KEY, auth
from tests.helpers.pdf_factory import text_pdf

CV = "/api/v1/cv/analyze"
EVAL = "/api/v1/evaluations"
RETRIEVAL = "/api/v1/retrieval/next-question"


def secure_client(tmp_path: Path) -> TestClient:
    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory=tmp_path / "missing-market",
            interview_auth_enabled=True,
            interview_auth_key=KEY,
            interview_db_path=tmp_path / "interviews.sqlite",
            interview_ownership_db_path=tmp_path / "owners.sqlite",
        )

    return TestClient(create_app(container_factory=factory))


@pytest.mark.parametrize("url", [CV, EVAL, RETRIEVAL])
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "not-a-bearer"},
        {"Authorization": "Bearer invalid"},
        auth(key="not-the-right-" + KEY),
        auth(expires_in=-1),
        auth(audience="other-api"),
        auth(issuer="untrusted"),
    ],
)
def test_candidate_endpoints_reject_unauthorized_before_parsing(
    tmp_path: Path, url: str, headers: dict[str, str]
) -> None:
    with secure_client(tmp_path) as client:
        # No multipart file or JSON body: authentication must win over 422.
        response = client.post(url, headers=headers)
        assert response.status_code == 401, (url, response.text)
        assert response.headers["www-authenticate"] == "Bearer"


def test_candidate_identity_is_signed_and_not_from_spoofed_headers(
    tmp_path: Path,
) -> None:
    with secure_client(tmp_path) as client:
        response = client.post(
            CV,
            headers={"X-User-Id": "alice", "X-Tenant-Id": "tenant-a"},
            files={"file": ("cv.pdf", text_pdf(["RAG engineer"]), "application/pdf")},
        )
        assert response.status_code == 401


def test_valid_candidate_token_can_analyze_ephemeral_cv(tmp_path: Path) -> None:
    with secure_client(tmp_path) as client:
        response = client.post(
            CV,
            headers=auth(subject="alice", tenant="tenant-a"),
            files={
                "file": (
                    "cv.pdf",
                    text_pdf(["RAG engineer using Docker and LangChain"]),
                    "application/pdf",
                )
            },
        )
        assert response.status_code == 200, response.text
        assert "rag" in response.json()["matched_skills"]
        assert client.post(
            CV,
            headers=auth(subject="bob", tenant="other-tenant"),
            files={"file": ("bad.pdf", b"bad input", "application/pdf")},
        ).status_code == 400


def test_unauthorized_request_never_invokes_cv_or_llm_services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden_service(self: ServiceContainer):
        raise AssertionError("CV service resolved before identity verified")

    monkeypatch.setattr(
        ServiceContainer, "cv_analysis_orchestration_service",
        property(forbidden_service),
    )
    with secure_client(tmp_path) as client:
        assert client.post(
            CV,
            files={"file": ("cv.pdf", b"%PDF-something", "application/pdf")},
        ).status_code == 401


def test_candidate_routes_are_still_deny_all_in_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ENV", "production")
    with secure_client(tmp_path) as client:
        for url in (CV, EVAL, RETRIEVAL):
            response = client.post(url, headers=auth())
            assert response.status_code == 404, (url, response.text)


def test_duplicate_authorization_headers_are_rejected(tmp_path: Path) -> None:
    with secure_client(tmp_path) as client:
        headers = list(auth().items()) + list(auth(subject="bob").items())
        response = client.post(EVAL, headers=headers)
        assert response.status_code == 401


def test_missing_upload_is_rejected_only_after_valid_auth(tmp_path: Path) -> None:
    with secure_client(tmp_path) as client:
        assert client.post(CV, headers=auth()).status_code == 422


def test_declared_oversized_upload_is_rejected_before_multipart_parse(
    tmp_path: Path,
) -> None:
    from src.api.security.candidate_body_gate import MAX_CV_MULTIPART_HTTP_BYTES

    with secure_client(tmp_path) as client:
        response = client.post(
            CV,
            headers={
                **auth(),
                "Content-Length": str(MAX_CV_MULTIPART_HTTP_BYTES + 1),
            },
            content=b"%PDF-",
        )
        assert response.status_code == 413, response.text



@pytest.mark.parametrize("env", ["development", "production", " PRODUCTION "])
def test_candidate_identity_does_not_bypass_interview_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    """Shared bearer verification must preserve the erasure ownership lock."""
    monkeypatch.setattr(settings, "ENV", env)
    base = "/api/v1/interview/sessions"
    with secure_client(tmp_path) as client:
        started = client.post(
            base, json={"max_questions": 2}, headers=auth()
        )
        assert started.status_code == 201, started.text
        sid = started.json()["session_id"]
        # Production default-deny still blocks the not-yet-owned CV surface.
        expected_cv_status = 404 if env.strip().lower() == "production" else 422
        assert client.post(CV, headers=auth()).status_code == expected_cv_status
        assert client.delete(
            f"{base}/{sid}", headers=auth(subject="other")
        ).status_code == 404
        assert client.delete(
            f"{base}/{sid}", headers=auth()
        ).status_code == 204
        assert client.get(
            f"{base}/{sid}", headers=auth()
        ).status_code == 404
