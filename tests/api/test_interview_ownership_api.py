"""Signed identity, tenant ownership, restart, and fail-closed API contracts."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.application.security.interview_ownership import (  # noqa: E402
    VerifiedInterviewPrincipal,
)
from src.config.settings import settings  # noqa: E402
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)
from src.infrastructure.persistence.sqlite_interview_ownership import (  # noqa: E402
    SQLiteInterviewOwnershipRepository,
)
from src.infrastructure.security.interview_token_verifier import (  # noqa: E402
    HMACInterviewTokenVerifier,
    InterviewAuthenticationError,
)

BASE = "/api/v1/interview/sessions"
KEY = "test-only-32-byte-interview-authentication-key-not-for-production"


def _b64(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def token(
    *,
    subject: str = "alice",
    tenant: str = "tenant-a",
    key: str = KEY,
    issuer: str = "interview-agent-local",
    audience: str = "interview-api",
    expires_in: int = 900,
    issued_offset: int = 0,
    alg: str = "HS256",
) -> str:
    now = int(time.time())
    header = {"alg": alg, "typ": "JWT"}
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": subject,
        "tid": tenant,
        "iat": now + issued_offset,
        "nbf": now + issued_offset,
        "exp": now + expires_in,
    }
    signed = ".".join(
        _b64(json.dumps(item, separators=(",", ":")).encode())
        for item in (header, claims)
    )
    signature = hmac.new(
        key.encode(), signed.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signed}.{_b64(signature)}"


def auth(
    *,
    subject: str = "alice",
    tenant: str = "tenant-a",
    **kwargs,
) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(subject=subject, tenant=tenant, **kwargs)}"}


def app_on(folder: Path) -> TestClient:
    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory="/nonexistent-market-data",
            interview_db_path=folder / "interviews.sqlite",
            interview_auth_enabled=True,
            interview_auth_key=KEY,
            interview_ownership_db_path=folder / "owners.sqlite",
        )

    return TestClient(create_app(container_factory=factory))


def test_start_requires_signed_identity_and_owner_can_read_answer(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        assert client.post(BASE, json={"max_questions": 2}).status_code == 401
        assert client.post(
            BASE, json={"max_questions": 2}, headers=auth(key="wrong-key-" + KEY)
        ).status_code == 401
        started = client.post(
            BASE, json={"max_questions": 2}, headers=auth()
        )
        assert started.status_code == 201, started.text
        session_id = started.json()["session_id"]
        assert client.get(f"{BASE}/{session_id}", headers=auth()).status_code == 200
        answered = client.post(
            f"{BASE}/{session_id}/answers",
            json={"answer": "test answer"},
            headers=auth(),
        )
        assert answered.status_code == 200, answered.text
        assert answered.json()["progress"]["answered"] == 1


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, 401),
        ({"Authorization": "not-bearer"}, 401),
        ({"Authorization": "Bearer garbage"}, 401),
        ({"Authorization": f"Bearer {token(subject='bob')}"}, 404),
        ({"Authorization": f"Bearer {token(tenant='tenant-b')}"}, 404),
        ({"Authorization": f"Bearer {token(expires_in=-1)}"}, 401),
        ({"Authorization": f"Bearer {token(issued_offset=300)}"}, 401),
        ({"Authorization": f"Bearer {token(audience='wrong-api')}"}, 401),
        ({"Authorization": f"Bearer {token(issuer='wrong-issuer')}"}, 401),
        ({"Authorization": f"Bearer {token(alg='none')}"}, 401),
    ],
)
def test_wrong_missing_or_expired_credentials_do_not_expose_other_users(
    tmp_path: Path, headers: dict[str, str], expected: int
) -> None:
    with app_on(tmp_path) as client:
        started = client.post(BASE, headers=auth(), json={"max_questions": 2})
        assert started.status_code == 201
        session_id = started.json()["session_id"]
        read = client.get(f"{BASE}/{session_id}", headers=headers)
        write = client.post(
            f"{BASE}/{session_id}/answers",
            headers=headers,
            json={"answer": "unauthorized"},
        )
        assert read.status_code == expected, read.text
        assert write.status_code == expected, write.text
        assert client.get(f"{BASE}/{session_id}", headers=auth()).json()[
            "progress"
        ]["answered"] == 0


def test_session_owner_survives_api_restart_but_cross_tenant_access_does_not(
    tmp_path: Path,
) -> None:
    with app_on(tmp_path) as first:
        body = first.post(BASE, headers=auth(), json={"max_questions": 3}).json()
        session_id = body["session_id"]
        assert first.post(
            f"{BASE}/{session_id}/answers",
            headers=auth(),
            json={"answer": "first answer"},
        ).status_code == 200

    with app_on(tmp_path) as restarted:
        assert restarted.get(
            f"{BASE}/{session_id}", headers=auth()
        ).json()["progress"]["answered"] == 1
        assert restarted.get(
            f"{BASE}/{session_id}", headers=auth(subject="bob")
        ).status_code == 404
        assert restarted.get(
            f"{BASE}/{session_id}", headers=auth(tenant="tenant-b")
        ).status_code == 404
        assert restarted.post(
            f"{BASE}/{session_id}/answers",
            headers=auth(),
            json={"answer": "second answer"},
        ).status_code == 200


def test_unbound_legacy_session_denied_in_secure_mode(tmp_path: Path) -> None:
    session_id = "legacy-unbound"
    owner = SQLiteInterviewOwnershipRepository(tmp_path / "owners.sqlite")
    assert not owner.is_owner(
        session_id=session_id,
        principal=VerifiedInterviewPrincipal(
            issuer="interview-agent-local",
            tenant_id="tenant-a",
            subject_id="alice",
        ),
    )
    with app_on(tmp_path) as client:
        assert client.get(
            f"{BASE}/{session_id}", headers=auth()
        ).status_code == 404
        assert client.post(
            f"{BASE}/{session_id}/answers",
            json={"answer": "unauthorized"},
            headers=auth(),
        ).status_code == 404


def test_duplicate_session_binding_cannot_transfer_ownership(tmp_path: Path) -> None:
    owner = SQLiteInterviewOwnershipRepository(tmp_path / "owners.sqlite")
    alice = VerifiedInterviewPrincipal(
        issuer="interview-agent-local", tenant_id="t", subject_id="alice"
    )
    bob = VerifiedInterviewPrincipal(
        issuer="interview-agent-local", tenant_id="t", subject_id="bob"
    )
    assert owner.bind(session_id="same-session", principal=alice)
    assert not owner.bind(session_id="same-session", principal=bob)
    assert owner.is_owner(session_id="same-session", principal=alice)
    assert not owner.is_owner(session_id="same-session", principal=bob)
    restarted = SQLiteInterviewOwnershipRepository(tmp_path / "owners.sqlite")
    assert restarted.is_owner(session_id="same-session", principal=alice)


def test_production_requires_auth_even_when_disabled_locally(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ENV", "production")
    with pytest.raises(RuntimeError, match="required in production"):
        ServiceContainer(interview_auth_enabled=False)
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        ServiceContainer(interview_auth_enabled=True, interview_auth_key="short")



@pytest.mark.parametrize(
    ("tenant", "subject"),
    [("tenant-a", "josé"), ("müşteri-1", "alice"), ("müşteri-1", "Søren")],
)
def test_unicode_identity_stays_authorized_after_owner_binding(
    tmp_path: Path, tenant: str, subject: str
) -> None:
    with app_on(tmp_path) as client:
        headers = auth(tenant=tenant, subject=subject)
        started = client.post(
            BASE, headers=headers, json={"max_questions": 2}
        )
        assert started.status_code == 201, started.text
        session_id = started.json()["session_id"]
        result = client.get(f"{BASE}/{session_id}", headers=headers)
        assert result.status_code == 200, result.text
        assert client.post(
            f"{BASE}/{session_id}/answers",
            json={"answer": "a valid answer"},
            headers=headers,
        ).status_code == 200
        assert client.get(
            f"{BASE}/{session_id}",
            headers=auth(tenant=tenant, subject="other-user"),
        ).status_code == 404


def test_malformed_session_id_is_non_enumerating_not_server_error(
    tmp_path: Path,
) -> None:
    with app_on(tmp_path) as client:
        assert client.get(
            f"{BASE}/invalid%20session", headers=auth()
        ).status_code == 404



@pytest.mark.parametrize(
    ("claim", "value"),
    [
        ("subject", "\\ud800"),
        ("subject", "\\udfff"),
        ("tenant", "\\ud800"),
        ("tenant", "\\udfff"),
    ],
)
def test_signed_unpaired_surrogate_claims_get_401_not_500(
    tmp_path: Path, claim: str, value: str
) -> None:
    # JSON encoding intentionally produces escaped surrogate bytes, so this
    # is a correctly signed JWT with an unpersistable identity claim.
    invalid_claim = chr(int(value.removeprefix("\\u"), 16))
    kwargs = {claim: invalid_claim}
    with app_on(tmp_path) as client:
        response = client.post(
            BASE,
            json={"max_questions": 2},
            headers=auth(**kwargs),
        )
        assert response.status_code == 401, response.text
        assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "bad_claims_segment",
    ["a+b", "a/b", "a=b"],
)
def test_non_base64url_claims_segment_gets_401(
    tmp_path: Path, bad_claims_segment: str
) -> None:
    header = _b64(b'{"alg":"HS256","typ":"JWT"}')
    malformed = f"{header}.{bad_claims_segment}.AAAA"
    with app_on(tmp_path) as client:
        response = client.get(
            f"{BASE}/unknown-session",
            headers={"Authorization": f"Bearer {malformed}"},
        )
        assert response.status_code == 401, response.text
        assert response.headers["www-authenticate"] == "Bearer"


def test_verified_principal_rejects_unpaired_unicode_surrogates() -> None:
    with pytest.raises(ValueError, match="subject_id"):
        VerifiedInterviewPrincipal(
            issuer="interview-agent-local",
            tenant_id="tenant-a",
            subject_id=chr(0xD800),
        )
    with pytest.raises(ValueError, match="tenant_id"):
        VerifiedInterviewPrincipal(
            issuer="interview-agent-local",
            tenant_id=chr(0xDFFF),
            subject_id="alice",
        )



@pytest.mark.parametrize("invalid_claims", ["é", "☃", chr(0xD800)])
def test_verifier_rejects_nonascii_claim_segment_before_encoding(
    invalid_claims: str,
) -> None:
    header = _b64(b'{"alg":"HS256","typ":"JWT"}')
    verifier = HMACInterviewTokenVerifier(
        signing_key=KEY,
        issuer="interview-agent-local",
        audience="interview-api",
    )
    with pytest.raises(InterviewAuthenticationError, match="invalid bearer"):
        verifier.authenticate(f"{header}.{invalid_claims}.AAAA")
