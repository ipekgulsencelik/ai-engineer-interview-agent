"""Server-side OIDC-to-API credential bridge for trusted Streamlit hosts.

Claims MUST come from Streamlit's verified st.login/st.user session, never a
browser form, query string, raw unsigned JWT payload, or untrusted HTTP header.
This is a constrained BFF-style bridge, not API-side OIDC JWKS verification.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit


class OIDCInterviewBridgeError(ValueError):
    """An OIDC session or trusted UI-to-API configuration is unacceptable."""


def _require_identity(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 256
        or not value.strip()
        or any(ord(char) < 32 for char in value)
    ):
        raise OIDCInterviewBridgeError(f"invalid {name}")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise OIDCInterviewBridgeError(f"invalid {name}") from exc
    return value


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _validate_target(api_url: str) -> None:
    """Never send bearer tokens across plaintext networks or userinfo URLs."""
    try:
        parts = urlsplit(api_url)
        hostname = parts.hostname
        _ = parts.port
    except ValueError as exc:
        raise OIDCInterviewBridgeError("invalid interview API URL") from exc
    if (
        not hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or (
            parts.scheme != "https"
            and not (
                parts.scheme == "http"
                and hostname in {"127.0.0.1", "localhost", "::1"}
            )
        )
    ):
        raise OIDCInterviewBridgeError("interview API requires HTTPS or loopback")


@dataclass(frozen=True, slots=True, kw_only=True)
class OIDCInterviewBridgeConfig:
    expected_oidc_issuer: str
    expected_oidc_client_id: str
    trusted_tenant_id: str
    api_issuer: str
    api_audience: str
    api_signing_key: str
    api_url: str

    def __post_init__(self) -> None:
        for field in (
            "expected_oidc_issuer",
            "expected_oidc_client_id",
            "trusted_tenant_id",
            "api_issuer",
            "api_audience",
        ):
            _require_identity(getattr(self, field), name=field)
        if not isinstance(self.api_signing_key, str):
            raise OIDCInterviewBridgeError("API signing key missing")
        try:
            encoded_key = self.api_signing_key.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise OIDCInterviewBridgeError("API signing key invalid") from exc
        if len(encoded_key) < 32:
            raise OIDCInterviewBridgeError("API signing key must be 32+ bytes")
        _validate_target(self.api_url)


class OIDCInterviewBearerBridge:
    """Mint a short-lived *API* JWT from an already verified OIDC UI session."""

    def __init__(
        self,
        config: OIDCInterviewBridgeConfig,
        *,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._config = config
        self._now = now

    def _identity(self, claims: Mapping[str, Any]) -> tuple[str, str]:
        if not isinstance(claims, Mapping):
            raise OIDCInterviewBridgeError("OIDC session unavailable")
        issuer = _require_identity(claims.get("iss"), name="OIDC issuer")
        subject = _require_identity(claims.get("sub"), name="OIDC subject")
        if issuer != self._config.expected_oidc_issuer:
            raise OIDCInterviewBridgeError("unexpected OIDC issuer")
        audience = claims.get("aud")
        allowed = (
            audience == self._config.expected_oidc_client_id
            if isinstance(audience, str)
            else (
                isinstance(audience, list)
                and all(isinstance(x, str) for x in audience)
                and self._config.expected_oidc_client_id in audience
            )
        )
        if not allowed:
            raise OIDCInterviewBridgeError("unexpected OIDC client audience")
        issued, expires = claims.get("iat"), claims.get("exp")
        not_before = claims.get("nbf", issued)
        if any(type(x) is not int for x in (issued, expires, not_before)):
            raise OIDCInterviewBridgeError("invalid OIDC session timestamps")
        now = int(self._now())
        if (
            issued > now + 30
            or not_before > now + 30
            or expires <= now
            or expires <= issued
        ):
            raise OIDCInterviewBridgeError("OIDC session expired")
        return issuer, subject

    def fingerprint(self, claims: Mapping[str, Any]) -> str:
        """Opaque per-user key for clearing cached UI data on login changes."""
        issuer, subject = self._identity(claims)
        data = "\0".join(
            (issuer, self._config.trusted_tenant_id, subject)
        ).encode("utf-8")
        return hashlib.sha256(data).hexdigest()

    def mint(self, claims: Mapping[str, Any]) -> str:
        """Issue a token for this one trusted API, expiring in at most 60s."""
        _, subject = self._identity(claims)
        issued_at = int(self._now())
        expires_at = min(int(claims["exp"]), issued_at + 60)
        if expires_at <= issued_at:
            raise OIDCInterviewBridgeError("OIDC session expired")
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "iss": self._config.api_issuer,
            "aud": self._config.api_audience,
            "sub": subject,
            # Server-configured tenant, never a browser-provided claim.
            "tid": self._config.trusted_tenant_id,
            "iat": issued_at,
            "nbf": issued_at,
            "exp": expires_at,
        }
        signed = ".".join(
            _b64(json.dumps(item, separators=(",", ":"), sort_keys=True).encode())
            for item in (header, payload)
        )
        signature = hmac.new(
            self._config.api_signing_key.encode("utf-8"),
            signed.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{signed}.{_b64(signature)}"
