from __future__ import annotations


class APIClientError(RuntimeError):
    """UI API request failure; status_code is None for transport errors."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
