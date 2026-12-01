"""Only a verified server-side OIDC session may mint interview API headers."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

pytest.importorskip("streamlit")

from src.config.settings import settings  # noqa: E402
from src.infrastructure.security.interview_token_verifier import (  # noqa: E402
    HMACInterviewTokenVerifier,
)
from src.ui.exceptions.api_client_error import APIClientError  # noqa: E402
from src.ui.security import streamlit_interview_auth as auth_ui  # noqa: E402

KEY = "test-only-ui-signing-secret-of-at-least-32-bytes"


def _configure_secure_ui(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENV", "development")
    monkeypatch.setattr(settings, "INTERVIEW_AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "INTERVIEW_UI_OIDC_ISSUER", "https://idp.test")
    monkeypatch.setattr(settings, "INTERVIEW_UI_OIDC_CLIENT_ID", "streamlit-client")
    monkeypatch.setattr(settings, "INTERVIEW_UI_TENANT_ID", "tenant-one")
    monkeypatch.setattr(settings, "INTERVIEW_AUTH_ISSUER", "interview-agent-local")
    monkeypatch.setattr(settings, "INTERVIEW_AUTH_AUDIENCE", "interview-api")
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "INTERVIEW_AUTH_HMAC_KEY", SecretStr(KEY))


def _claims(*, subject: str = "candidate-a") -> dict[str, object]:
    now = int(time.time())
    return {
        "iss": "https://idp.test",
        "sub": subject,
        "aud": "streamlit-client",
        "iat": now - 5,
        "exp": now + 900,
    }


def test_server_oidc_claims_mint_authenticated_bearer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_secure_ui(monkeypatch)
    monkeypatch.setattr(
        auth_ui.st,
        "user",
        SimpleNamespace(is_logged_in=True, to_dict=lambda: _claims()),
        raising=False,
    )
    result = auth_ui.interview_api_headers()
    assert result is not None
    assert result["Authorization"].startswith("Bearer ")
    token = result["Authorization"].removeprefix("Bearer ")
    verifier = HMACInterviewTokenVerifier(
        signing_key=KEY,
        issuer=settings.INTERVIEW_AUTH_ISSUER,
        audience=settings.INTERVIEW_AUTH_AUDIENCE,
    )
    principal = verifier.authenticate(token)
    assert principal.subject_id == "candidate-a"
    assert principal.tenant_id == "tenant-one"


def test_missing_login_and_expired_identity_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_secure_ui(monkeypatch)
    monkeypatch.setattr(
        auth_ui.st, "user",
        SimpleNamespace(is_logged_in=False), raising=False,
    )
    with pytest.raises(APIClientError) as exc:
        auth_ui.interview_api_headers()
    assert exc.value.status_code == 401

    expired = {**_claims(), "exp": int(time.time()) - 1}
    monkeypatch.setattr(
        auth_ui.st,
        "user",
        SimpleNamespace(is_logged_in=True, to_dict=lambda: expired),
        raising=False,
    )
    with pytest.raises(APIClientError) as exc:
        auth_ui.interview_api_headers()
    assert exc.value.status_code == 401


def test_production_ui_rejects_unauthenticated_demo_bypass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENV", "production")
    monkeypatch.setattr(settings, "INTERVIEW_AUTH_ENABLED", False)
    with pytest.raises(APIClientError, match="required"):
        auth_ui.interview_api_headers()



def test_native_streamlit_oidc_dependencies_are_installed() -> None:
    """Detect absent auth extras before the first st.login() click."""
    from authlib.integrations.starlette_client import OAuth

    assert OAuth is not None


def test_whitespace_normalized_production_cannot_bypass_ui_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENV", " production ")
    monkeypatch.setattr(settings, "INTERVIEW_AUTH_ENABLED", False)
    with pytest.raises(APIClientError, match="required"):
        auth_ui.interview_api_headers()
