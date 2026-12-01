"""Identity-bound Streamlit bridge -> FastAPI ownership integration."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("streamlit")
pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)
from src.ui.security.oidc_interview_bearer import (  # noqa: E402
    OIDCInterviewBearerBridge,
    OIDCInterviewBridgeConfig,
)
from src.ui.services.api_client import APIClient  # noqa: E402
from src.ui.services.http_client import HTTPClient  # noqa: E402

KEY = "streamlit-server-trusted-hmac-key-32-bytes-test-only"
BASE = "/api/v1/interview/sessions"

# Existing Streamlit AppTest cases monkeypatch these classmethods globally.
# Capture the real descriptors at module collection time to isolate this test.
_ORIGINAL_START = APIClient.start_interview.__func__
_ORIGINAL_SUBMIT = APIClient.submit_interview_answer.__func__
_ORIGINAL_GET = APIClient.get_interview.__func__
_ORIGINAL_MARKET = APIClient.get_market.__func__
_ORIGINAL_CV = APIClient.analyze_cv.__func__
_ORIGINAL_EVALUATE = APIClient.evaluate_answer.__func__
_ORIGINAL_NEXT_QUESTION = APIClient.get_next_question.__func__


def bridge() -> OIDCInterviewBearerBridge:
    return OIDCInterviewBearerBridge(
        OIDCInterviewBridgeConfig(
            expected_oidc_issuer="https://auth.example.test/realms/interview",
            expected_oidc_client_id="streamlit-login",
            trusted_tenant_id="tenant-1",
            api_issuer="interview-agent-local",
            api_audience="interview-api",
            api_signing_key=KEY,
            api_url="http://127.0.0.1:8000",
        )
    )


def bearer(subject: str) -> dict[str, str]:
    now = int(time.time())
    signed = bridge().mint(
        {
            "iss": "https://auth.example.test/realms/interview",
            "aud": "streamlit-login",
            "sub": subject,
            "iat": now - 5,
            "nbf": now - 5,
            "exp": now + 900,
            "tid": "untrusted-attacker-tenant",
        }
    )
    return {"Authorization": f"Bearer {signed}"}


def api(tmp_path: Path) -> TestClient:
    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory="/nonexistent-market-data",
            interview_db_path=tmp_path / "interviews.sqlite",
            interview_auth_enabled=True,
            interview_auth_key=KEY,
            interview_ownership_db_path=tmp_path / "owners.sqlite",
        )

    return TestClient(create_app(container_factory=factory))


def test_oidc_bridge_token_can_start_resume_and_isolate_sessions(
    tmp_path: Path,
) -> None:
    with api(tmp_path) as client:
        start = client.post(
            BASE,
            headers=bearer("subject-a"),
            json={"max_questions": 3},
        )
        assert start.status_code == 201, start.text
        sid = start.json()["session_id"]
        assert client.get(f"{BASE}/{sid}", headers=bearer("subject-a")).status_code == 200
        assert client.get(f"{BASE}/{sid}", headers=bearer("subject-b")).status_code == 404
        assert client.post(
            f"{BASE}/{sid}/answers",
            headers=bearer("subject-b"),
            json={"answer": "unauthorized"},
        ).status_code == 404
        answer = client.post(
            f"{BASE}/{sid}/answers",
            headers=bearer("subject-a"),
            json={"answer": "authorized answer"},
        )
        assert answer.status_code == 200, answer.text
        assert answer.json()["progress"]["answered"] == 1


def test_api_client_sends_per_request_headers_to_interview_routes_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ui.services import api_client

    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(
        api_client, "interview_api_headers",
        lambda: {"Authorization": "Bearer ephemeral-test-token"},
    )

    def fake_post(cls: object, **kwargs: Any) -> dict[str, Any]:
        sent.append({"method": "post", **kwargs})
        return {"ok": True}

    def fake_get(cls: object, **kwargs: Any) -> dict[str, Any]:
        sent.append({"method": "get", **kwargs})
        return {"ok": True}

    monkeypatch.setattr(HTTPClient, "post_json", classmethod(fake_post))
    monkeypatch.setattr(HTTPClient, "get_json", classmethod(fake_get))
    _ORIGINAL_START(
        APIClient, starting_level="JR", cv_skills=[], max_questions=3
    )
    _ORIGINAL_SUBMIT(APIClient, session_id="opaque", answer="an answer")
    _ORIGINAL_GET(APIClient, session_id="opaque")
    _ORIGINAL_MARKET(APIClient)
    assert len(sent) == 4
    for item in sent[:3]:
        assert item["headers"] == {
            "Authorization": "Bearer ephemeral-test-token"
        }
    assert "headers" not in sent[3]  # Market endpoint not changed by this PR.


def test_candidate_api_client_scopes_bearer_to_cv_and_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ui.services import api_client

    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(
        api_client,
        "interview_api_headers",
        lambda: {"Authorization": "Bearer candidate-ephemeral-token"},
    )

    def fake_post(cls: object, **kwargs: Any) -> dict[str, Any]:
        sent.append({"method": "post", **kwargs})
        return {"ok": True}

    def fake_file(cls: object, **kwargs: Any) -> dict[str, Any]:
        sent.append({"method": "file", **kwargs})
        return {"ok": True}

    monkeypatch.setattr(HTTPClient, "post_json", classmethod(fake_post))
    monkeypatch.setattr(HTTPClient, "post_file", classmethod(fake_file))
    _ORIGINAL_CV(
        APIClient, filename="candidate.pdf", content=b"%PDF-mock"
    )
    _ORIGINAL_EVALUATE(
        APIClient, question_id="q1", answer="My answer"
    )
    _ORIGINAL_NEXT_QUESTION(
        APIClient, query="graph systems"
    )
    assert len(sent) == 3
    for call in sent:
        assert call["headers"] == {
            "Authorization": "Bearer candidate-ephemeral-token"
        }
    assert sent[0]["method"] == "file"


def test_authenticated_cv_upload_never_follows_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ui.exceptions.api_client_error import APIClientError

    observed: list[dict[str, Any]] = []

    class Redirect:
        status_code = 307

    def fake_post(url: str, **kwargs: Any) -> Redirect:
        observed.append({"url": url, **kwargs})
        return Redirect()

    monkeypatch.setattr(HTTPClient._session, "post", fake_post)
    with pytest.raises(APIClientError) as exc:
        HTTPClient.post_file(
            url="https://api.example.test/api/v1/cv/analyze",
            field="file",
            filename="candidate.pdf",
            content=b"%PDF-synthetic",
            content_type="application/pdf",
            timeout=15,
            headers={"Authorization": "Bearer short-lived-api-token"},
        )
    assert exc.value.status_code == 307
    assert len(observed) == 1
    assert observed[0]["allow_redirects"] is False
    assert observed[0]["headers"]["Authorization"] == (
        "Bearer short-lived-api-token"
    )


@pytest.mark.parametrize("method", ["post_json", "get_json"])
def test_authenticated_json_http_requests_refuse_redirects(
    monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    from src.ui.exceptions.api_client_error import APIClientError

    observed: list[dict[str, Any]] = []

    class Redirect:
        status_code = 302

        def raise_for_status(self) -> None:
            pass

    def fake_request(url: str, **kwargs: Any) -> Redirect:
        observed.append({"url": url, **kwargs})
        return Redirect()

    target = "post" if method == "post_json" else "get"
    monkeypatch.setattr(HTTPClient._session, target, fake_request)
    kwargs: dict[str, Any] = {
        "url": "https://api.example.test/api/v1/evaluations",
        "timeout": 10,
        "headers": {"Authorization": "Bearer ephemeral-secret"},
    }
    if method == "post_json":
        kwargs["payload"] = {"answer": "hello"}
    with pytest.raises(APIClientError) as exc:
        getattr(HTTPClient, method)(**kwargs)
    assert exc.value.status_code == 302
    assert observed[0]["allow_redirects"] is False
