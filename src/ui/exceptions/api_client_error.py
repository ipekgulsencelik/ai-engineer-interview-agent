from __future__ import annotations


class APIClientError(RuntimeError):
    """
    UI API client operation failed. The message is safe to show to the user.
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class APIUnauthorizedError(APIClientError):
    """The API rejected the request: not signed in, or the session expired."""
