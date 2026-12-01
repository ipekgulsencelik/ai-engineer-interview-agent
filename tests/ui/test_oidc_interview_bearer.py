"""Trusted OIDC session-to-API bearer bridge contracts."""

from __future__ import annotations

import base64
import json
from dataclasses import replace

import pytest

from src.infrastructure.security.interview_token_verifier import (
    HMACInterviewTokenVerifier,
    InterviewAuthenticationError,
)
from src.ui.security.oidc_interview_bearer import (
    OIDCInterviewBearerBridge,
    OIDCInterviewBridgeConfig,
    OIDCInterviewBridgeError,
)

NOW = 1_900_000_000
KEY = "bridge-test-32-byte-hmac-secret-not-for-deployment"
CONFIG = OIDCInterviewBridgeConfig(
    expected_oidc_issuer="https://identity.example.org/realm",
    expected_oidc_client_id="streamlit-client",
    trusted_tenant_id="verified-tenant",
    api_issuer="interview-agent-local",
    api_audience="interview-api",
    api_signing_key=KEY,
    api_url="http://127.0.0.1:8000",
)


def claims(
    *, subject: str = "candidate-a", issuer: str = CONFIG.expected_oidc_issuer,
    audience: object = "streamlit-client", expires: int = NOW + 900,
    issued: int = NOW - 30,
) -> dict[str, object]:
    return {
        "iss": issuer,
        "aud": audience,
        "sub": subject,
        "iat": issued,
        "exp": expires,
        "nbf": issued,
        "tid": "malicious-user-supplied-tenant",
    }


def _bridge() -> OIDCInterviewBearerBridge:
    return OIDCInterviewBearerBridge(CONFIG, now=lambda: NOW)


def _api_verifier() -> HMACInterviewTokenVerifier:
    return HMACInterviewTokenVerifier(
        signing_key=KEY,
        issuer=CONFIG.api_issuer,
        audience=CONFIG.api_audience,
        now=lambda: NOW,
    )


def _payload(token: str) -> dict[str, object]:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def test_minted_bearer_verifies_and_tenant_is_server_owned() -> None:
    bridge = _bridge()
    token = bridge.mint(claims())
    principal = _api_verifier().authenticate(token)
    assert principal.issuer == CONFIG.api_issuer
    assert principal.subject_id == "candidate-a"
    assert principal.tenant_id == "verified-tenant"
    assert _payload(token)["exp"] == NOW + 60
    assert _payload(token)["tid"] == CONFIG.trusted_tenant_id


def test_bearer_expiry_never_exceeds_oidc_session_expiry() -> None:
    token = _bridge().mint(claims(expires=NOW + 12))
    assert _payload(token)["exp"] == NOW + 12
    assert _api_verifier().authenticate(token).subject_id == "candidate-a"


def test_identity_fingerprint_is_stable_and_scoped_to_user() -> None:
    bridge = _bridge()
    first = bridge.fingerprint(claims())
    assert first == bridge.fingerprint(claims())
    assert first != bridge.fingerprint(claims(subject="candidate-b"))
    assert len(first) == 64
    assert "candidate-a" not in first


@pytest.mark.parametrize(
    "bad_claims",
    [
        claims(issuer="https://attacker.invalid"),
        claims(audience="wrong-client"),
        claims(audience=["wrong-client"]),
        claims(expires=NOW),
        claims(issued=NOW + 1000),
        claims(subject=""),
        claims(subject=chr(0xD800)),
        {**claims(), "exp": True},
        {**claims(), "sub": None},
        {**claims(), "iat": "yesterday"},
        {**claims(), "nbf": NOW + 1000},
        {**claims(), "aud": 1337},
        {},
    ],
)
def test_bad_oidc_session_fails_closed(bad_claims: dict[str, object]) -> None:
    bridge = _bridge()
    with pytest.raises(OIDCInterviewBridgeError):
        bridge.mint(bad_claims)


def test_multiple_audiences_require_expected_client() -> None:
    verifier = _api_verifier()
    token = _bridge().mint(claims(audience=["resource-api", "streamlit-client"]))
    assert verifier.authenticate(token).subject_id == "candidate-a"


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com:8000",
        "http://10.0.0.9:8000",
        "ftp://localhost:8000",
        "http://user:secret@127.0.0.1:8000",
        "https://api.example.com:8000/?token=x",
        "",
        "not-a-url",
    ],
)
def test_bridge_does_not_send_bearer_to_unsafe_target(url: str) -> None:
    with pytest.raises(OIDCInterviewBridgeError):
        replace(CONFIG, api_url=url)


def test_https_target_and_local_ipv6_loopback_are_acceptable() -> None:
    replace(CONFIG, api_url="https://api.example.com")
    replace(CONFIG, api_url="http://[::1]:8000")


def test_missing_config_and_short_hmac_keys_fail_closed() -> None:
    with pytest.raises(OIDCInterviewBridgeError):
        replace(CONFIG, api_signing_key="short")
    with pytest.raises(OIDCInterviewBridgeError):
        replace(CONFIG, expected_oidc_issuer="")


def test_wrong_signing_key_is_rejected_by_api_verifier() -> None:
    token = _bridge().mint(claims())
    wrong = HMACInterviewTokenVerifier(
        signing_key="different-32-byte-secret-not-for-production",
        issuer=CONFIG.api_issuer,
        audience=CONFIG.api_audience,
        now=lambda: NOW,
    )
    with pytest.raises(InterviewAuthenticationError):
        wrong.authenticate(token)
