from __future__ import annotations

from typing import Any

import requests

from src.ui.exceptions.api_client_error import (
    APIClientError,
)
from src.ui.validators.api_response_validator import (
    APIResponseValidator,
)


class HTTPClient:
    """
    Thin HTTP client wrapper for Streamlit UI services.
    """

    _session = requests.Session()

    @classmethod
    def post_json(
        cls,
        *,
        url: str,
        payload: dict[str, Any],
        timeout: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            extra: dict[str, Any] = {}
            if headers is not None:
                extra["headers"] = headers
                if any(key.lower() == "authorization" for key in headers):
                    extra["allow_redirects"] = False
            response = cls._session.post(
                url,
                json=payload,
                timeout=timeout,
                **extra,
            )

            if (
                extra.get("allow_redirects") is False
                and 300 <= response.status_code < 400
            ):
                raise APIClientError(
                    "Authenticated API redirects are not allowed.",
                    status_code=response.status_code,
                )
            response.raise_for_status()

            return APIResponseValidator.validate_json_object(
                value=response.json(),
            )

        except requests.RequestException as exc:
            raise APIClientError(
                "API request failed.",
            ) from exc

    @classmethod
    def get_json(
        cls,
        *,
        url: str,
        timeout: int,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            extra: dict[str, Any] = {}
            if headers is not None:
                extra["headers"] = headers
                if any(key.lower() == "authorization" for key in headers):
                    extra["allow_redirects"] = False
            response = cls._session.get(
                url,
                timeout=timeout,
                **extra,
            )
            if (
                extra.get("allow_redirects") is False
                and 300 <= response.status_code < 400
            ):
                raise APIClientError(
                    "Authenticated API redirects are not allowed.",
                    status_code=response.status_code,
                )
            response.raise_for_status()
            return APIResponseValidator.validate_json_object(
                value=response.json(),
            )
        except requests.HTTPError as exc:
            raise APIClientError(
                "API request failed.",
                status_code=(
                    exc.response.status_code if exc.response is not None else None
                ),
            ) from exc
        except requests.RequestException as exc:
            raise APIClientError(
                "API request failed.",
            ) from exc

    @classmethod
    def get_bytes(
        cls,
        *,
        url: str,
        timeout: int,
        max_bytes: int,
        headers: dict[str, str] | None = None,
    ) -> tuple[bytes, str]:
        """Binary GET (e.g. question audio): no redirects, bounded size."""
        try:
            extra: dict[str, Any] = {"allow_redirects": False, "stream": True}
            if headers is not None:
                extra["headers"] = headers
            with cls._session.get(url, timeout=timeout, **extra) as response:
                if response.status_code >= 300:
                    raise APIClientError("API request failed.", status_code=response.status_code)
                content = response.raw.read(max_bytes + 1, decode_content=True)
                media_type = response.headers.get("content-type", "application/octet-stream")
        except requests.RequestException as exc:
            raise APIClientError("API request failed.") from exc
        if len(content) > max_bytes:
            raise APIClientError("API response too large.")
        return content, media_type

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
        try:
            extra: dict[str, Any] = {"allow_redirects": False}
            if headers is not None:
                extra["headers"] = headers
            response = cls._session.post(
                url,
                files={field: (filename, content, content_type)},
                timeout=timeout,
                **extra,
            )
        except requests.RequestException as exc:
            raise APIClientError("API request failed.") from exc
        # Never replay an upload or its bearer credential to a redirect target.
        if 300 <= response.status_code < 400:
            raise APIClientError(
                "Upload request was redirected.", status_code=response.status_code
            )
        if response.status_code >= 400:
            raise APIClientError(
                _error_detail(response), status_code=response.status_code
            )
        return APIResponseValidator.validate_json_object(value=response.json())


def _error_detail(response: requests.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    return detail if isinstance(detail, str) else f"API error {response.status_code}."
