from __future__ import annotations

from typing import Any

import requests

from src.ui.exceptions.api_client_error import (
    APIClientError,
    APIUnauthorizedError,
)
from src.ui.validators.api_response_validator import (
    APIResponseValidator,
)


class HTTPClient:
    """
    Thin HTTP client wrapper for Streamlit UI services.

    Holds no credentials: the Streamlit server serves many users from one
    process, so the bearer token is passed per call by the caller (from that
    user's st.session_state), never stored on this shared class.
    """

    _session = requests.Session()

    @classmethod
    def request(
        cls,
        method: str,
        *,
        url: str,
        timeout: int,
        json: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        try:
            response = cls._session.request(
                method,
                url,
                json=json,
                files=files,
                headers=headers,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise APIClientError("Could not reach the interview API.") from exc

        if response.status_code == 401:
            raise APIUnauthorizedError(_error_detail(response), status_code=401)
        if response.status_code >= 400:
            raise APIClientError(_error_detail(response), status_code=response.status_code)
        if response.status_code == 204 or not response.content:
            return None
        return APIResponseValidator.validate_json_object(value=response.json())

    @classmethod
    def post_json(
        cls,
        *,
        url: str,
        payload: dict[str, Any],
        timeout: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return cls.request("POST", url=url, json=payload, timeout=timeout, headers=headers) or {}

    @classmethod
    def get_json(
        cls,
        *,
        url: str,
        timeout: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return cls.request("GET", url=url, timeout=timeout, headers=headers) or {}

    @classmethod
    def post_file(
        cls,
        *,
        url: str,
        field: str,
        filename: str,
        content: bytes,
        content_type: str,
        timeout: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return (
            cls.request(
                "POST",
                url=url,
                files={field: (filename, content, content_type)},
                timeout=timeout,
                headers=headers,
            )
            or {}
        )


def _error_detail(response: requests.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    return detail if isinstance(detail, str) else f"API error {response.status_code}."
