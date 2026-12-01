"""Identity-bound access to interview checkpoints (application boundary).

This component does not authenticate users. Only a trusted authentication
adapter can produce VerifiedInterviewPrincipal for use here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class InterviewOwnershipError(RuntimeError):
    """Ownership store is unavailable or an ownership invariant failed."""


class InterviewAccessDenied(RuntimeError):
    """Non-enumerating error: missing and unauthorized sessions are identical."""


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedInterviewPrincipal:
    issuer: str
    tenant_id: str
    subject_id: str

    def __post_init__(self) -> None:
        for name in ("issuer", "tenant_id", "subject_id"):
            value = getattr(self, name)
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 256
                or any(ord(char) < 32 for char in value)
            ):
                raise ValueError(f"invalid verified identity {name}")
            # json.loads accepts lone UTF-16 surrogate escapes, but SQLite
            # cannot persist those strings as UTF-8. Reject at the trusted
            # principal boundary, before any candidate checkpoint is created.
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ValueError(f"invalid verified identity {name}") from exc


class InterviewOwnershipPort(Protocol):
    """Atomic first-writer binding and exact owner verification."""

    def bind(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool: ...

    def is_owner(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool: ...


class InterviewOwnershipService:
    """Authorization is checked *before* accessing the LangGraph checkpointer."""

    def __init__(self, repository: InterviewOwnershipPort) -> None:
        self._repository = repository

    def bind_new(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> None:
        if not self._repository.bind(session_id=session_id, principal=principal):
            raise InterviewOwnershipError("interview ownership already bound")

    def assert_owner(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> None:
        if not self._repository.is_owner(session_id=session_id, principal=principal):
            raise InterviewAccessDenied("Interview session not found.")
