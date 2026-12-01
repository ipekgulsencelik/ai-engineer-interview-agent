"""Trusted Streamlit session adapter for the interview API.

Only the Streamlit server sees the shared API-signing key. Browser-entered
claims, URL params and arbitrary client headers are never identity sources.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from src.config.environment import is_production_environment
from src.config.settings import settings
from src.ui.constants.api_routes import BASE_API_URL
from src.ui.exceptions.api_client_error import APIClientError
from src.ui.security.oidc_interview_bearer import (
    OIDCInterviewBearerBridge,
    OIDCInterviewBridgeConfig,
    OIDCInterviewBridgeError,
)

_AUTH_SUBJECT_KEY = "_verified_interview_auth_fingerprint"


def _bridge() -> OIDCInterviewBearerBridge:
    config = OIDCInterviewBridgeConfig(
        expected_oidc_issuer=settings.INTERVIEW_UI_OIDC_ISSUER,
        expected_oidc_client_id=settings.INTERVIEW_UI_OIDC_CLIENT_ID,
        trusted_tenant_id=settings.INTERVIEW_UI_TENANT_ID,
        api_issuer=settings.INTERVIEW_AUTH_ISSUER,
        api_audience=settings.INTERVIEW_AUTH_AUDIENCE,
        api_signing_key=settings.INTERVIEW_AUTH_HMAC_KEY.get_secret_value(),
        api_url=BASE_API_URL,
    )
    return OIDCInterviewBearerBridge(config)


def _verified_claims() -> dict[str, Any]:
    user = st.user
    if not getattr(user, "is_logged_in", False):
        raise OIDCInterviewBridgeError("No authenticated Streamlit session")
    claims = user.to_dict()
    if not isinstance(claims, dict):
        raise OIDCInterviewBridgeError("Invalid Streamlit session claims")
    return claims


def _clear_cached_interview(*, clear_url: bool) -> None:
    st.session_state.pop("interview", None)
    # CV analysis is candidate-specific and must never cross user sessions.
    st.session_state.pop("cv_analysis", None)
    st.session_state.pop(_AUTH_SUBJECT_KEY, None)
    if clear_url:
        st.query_params.pop("interview", None)


def require_interview_login() -> bool:
    """Gate the UI before any page renders personal interview data."""
    if not settings.INTERVIEW_AUTH_ENABLED:
        if is_production_environment(settings.ENV):
            _clear_cached_interview(clear_url=True)
            st.error("Interview authentication must be enabled in production.")
            return False
        return True  # Local demo mode only. Never expose it to real users.
    try:
        if not getattr(st.user, "is_logged_in", False):
            _clear_cached_interview(clear_url=True)
            st.title("Sign in to AI Engineer Interview")
            st.info("An authenticated account is required to continue.")
            if st.button("Sign in"):
                st.login()
            return False
        claims = _verified_claims()
        fingerprint = _bridge().fingerprint(claims)
    except OIDCInterviewBridgeError:
        _clear_cached_interview(clear_url=True)
        st.error("Your sign-in session is unavailable or expired.")
        if st.button("Sign out"):
            st.logout()
        return False

    previous = st.session_state.get(_AUTH_SUBJECT_KEY)
    if previous is not None and previous != fingerprint:
        # Streamlit session state may survive an auth-identity transition.
        # Never render cached answers belonging to the previous user.
        _clear_cached_interview(clear_url=True)
    st.session_state[_AUTH_SUBJECT_KEY] = fingerprint
    return True


def interview_api_headers() -> dict[str, str] | None:
    """Mint per-request server-only bearer, never cache the JWT in UI state."""
    if not settings.INTERVIEW_AUTH_ENABLED:
        if is_production_environment(settings.ENV):
            raise APIClientError("Interview authentication is required.")
        return None
    try:
        token = _bridge().mint(_verified_claims())
    except OIDCInterviewBridgeError as exc:
        raise APIClientError(
            "Authenticated interview session required.", status_code=401
        ) from exc
    return {"Authorization": f"Bearer {token}"}



def logout_interview_user() -> None:
    """Drop candidate-specific page state before native OIDC logout."""
    if not settings.INTERVIEW_AUTH_ENABLED:
        return
    _clear_cached_interview(clear_url=True)
    st.logout()
