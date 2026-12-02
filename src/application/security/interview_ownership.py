"""Identity-bound access to interview checkpoints (application boundary).

This component does not authenticate users. Only a trusted authentication
adapter can produce VerifiedInterviewPrincipal for use here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ContextManager, Protocol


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
            # JSON may decode a lone UTF-16 surrogate, but SQLite cannot persist it.
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ValueError(f"invalid verified identity {name}") from exc


class InterviewOwnershipPort(Protocol):
    """Atomic first-writer binding and exact owner verification."""

    def exclusive(self) -> ContextManager[None]: ...

    def bind(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool: ...

    def begin_delete(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool: ...

    def pending_deletions(self, *, limit: int) -> tuple[str, ...]: ...

    def mark_expired_before(self, *, cutoff: int, limit: int) -> int: ...

    def finish_delete(self, *, session_id: str) -> None: ...

    def record_delete_failure(self, *, session_id: str) -> None: ...

    def is_owner(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool: ...

    def active_sessions(
        self, *, principal: VerifiedInterviewPrincipal, limit: int
    ) -> tuple[tuple[str, int], ...]: ...


class InterviewOwnershipService:
    """Authorization is checked *before* accessing the LangGraph checkpointer."""

    def __init__(self, repository: InterviewOwnershipPort) -> None:
        self._repository = repository

    def operation(self) -> ContextManager[None]:
        """Cross-process exclusive gate for API graph operations and erasure."""
        return self._repository.exclusive()

    def begin_delete(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> bool:
        return self._repository.begin_delete(session_id=session_id, principal=principal)

    def pending_deletions(self, *, limit: int) -> tuple[str, ...]:
        return self._repository.pending_deletions(limit=limit)

    def mark_expired_before(self, *, cutoff: int, limit: int) -> int:
        return self._repository.mark_expired_before(cutoff=cutoff, limit=limit)

    def finish_delete(self, *, session_id: str) -> None:
        self._repository.finish_delete(session_id=session_id)

    def record_delete_failure(self, *, session_id: str) -> None:
        self._repository.record_delete_failure(session_id=session_id)

    def bind_new(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> None:
        if not self._repository.bind(session_id=session_id, principal=principal):
            raise InterviewOwnershipError("interview ownership already bound")

    def owned_sessions(
        self, *, principal: VerifiedInterviewPrincipal, limit: int
    ) -> tuple[tuple[str, int], ...]:
        """(session_id, created_at) of the principal's active interviews, newest first."""
        return self._repository.active_sessions(principal=principal, limit=limit)

    def assert_owner(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> None:
        if not self._repository.is_owner(session_id=session_id, principal=principal):
            raise InterviewAccessDenied("Interview session not found.")
