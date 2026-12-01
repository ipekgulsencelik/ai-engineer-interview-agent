"""Pinned-HS256 verifier for short-lived, trusted-issuer interview tokens.

A token is minted only by an external trusted identity service/operator;
the interview API never accepts client-asserted subject or tenant headers.
This is an incremental first-party JWT boundary, not OIDC/JWKS federation.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from collections.abc import Callable
from typing import Any

from src.application.security.interview_ownership import VerifiedInterviewPrincipal

_PART = re.compile(r"[A-Za-z0-9_-]+\Z")
MAX_TOKEN_LENGTH = 4096


class InterviewAuthenticationError(ValueError):
    """The bearer credential is missing, invalid, expired, or untrusted."""


def _decode_json(segment: str) -> dict[str, Any]:
    if not segment or _PART.fullmatch(segment) is None:
        raise InterviewAuthenticationError("invalid bearer credential")
    try:
        raw = base64.urlsafe_b64decode(
            segment + "=" * (-len(segment) % 4)
        )
        payload: Any = json.loads(raw)
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise InterviewAuthenticationError("invalid bearer credential") from exc
    if not isinstance(payload, dict):
        raise InterviewAuthenticationError("invalid bearer credential")
    return payload


class HMACInterviewTokenVerifier:
    """Strict issuer/audience/expiry checks, constant-time MAC verification."""

    def __init__(
        self,
        *,
        signing_key: str,
        issuer: str,
        audience: str,
        now: Callable[[], float] = time.time,
        max_lifetime_seconds: int = 3600,
    ) -> None:
        if not isinstance(signing_key, str) or len(signing_key.encode()) < 32:
            raise ValueError("interview signing key must be at least 32 bytes")
        if not issuer or not audience:
            raise ValueError("interview issuer and audience are required")
        if not 1 <= max_lifetime_seconds <= 86400:
            raise ValueError("max token lifetime must be 1..86400 seconds")
        self._key = signing_key.encode("utf-8")
        self._issuer = issuer
        self._audience = audience
        self._now = now
        self._max_lifetime = max_lifetime_seconds

    def authenticate(self, token: str) -> VerifiedInterviewPrincipal:
        if (
            not isinstance(token, str)
            or not 1 <= len(token) <= MAX_TOKEN_LENGTH
            or token.count(".") != 2
        ):
            raise InterviewAuthenticationError("invalid bearer credential")
        header_b64, claims_b64, signature_b64 = token.split(".")
        if (
            not signature_b64
            or _PART.fullmatch(signature_b64) is None
            or not claims_b64
            or _PART.fullmatch(claims_b64) is None
        ):
            raise InterviewAuthenticationError("invalid bearer credential")
        header = _decode_json(header_b64)
        if header != {"alg": "HS256", "typ": "JWT"}:
            raise InterviewAuthenticationError("unsupported token header")
        signed = f"{header_b64}.{claims_b64}".encode("ascii")
        try:
            signature = base64.urlsafe_b64decode(
                signature_b64 + "=" * (-len(signature_b64) % 4)
            )
        except (ValueError, binascii.Error) as exc:
            raise InterviewAuthenticationError("invalid bearer credential") from exc
        expected = hmac.new(self._key, signed, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, signature):
            raise InterviewAuthenticationError("invalid bearer credential")
        payload = _decode_json(claims_b64)
        if (
            payload.get("iss") != self._issuer
            or payload.get("aud") != self._audience
        ):
            raise InterviewAuthenticationError("untrusted token issuer or audience")
        issued = payload.get("iat")
        expires = payload.get("exp")
        not_before = payload.get("nbf", issued)
        if any(type(value) is not int for value in (issued, expires, not_before)):
            raise InterviewAuthenticationError("token timestamps must be integers")
        now = int(self._now())
        if (
            issued > now + 30
            or not_before > now + 30
            or expires <= now
            or expires <= issued
            or expires - issued > self._max_lifetime
        ):
            raise InterviewAuthenticationError("expired or invalid bearer credential")
        try:
            return VerifiedInterviewPrincipal(
                issuer=self._issuer,
                tenant_id=payload["tid"],
                subject_id=payload["sub"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InterviewAuthenticationError("invalid bearer identity") from exc
