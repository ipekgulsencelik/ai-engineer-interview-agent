"""Owner-authorized, recoverable two-phase interview erasure."""

from __future__ import annotations

from typing import Protocol

from src.application.security.interview_ownership import (
    InterviewAccessDenied,
    InterviewOwnershipService,
    VerifiedInterviewPrincipal,
)


class InterviewCheckpointDeletionPort(Protocol):
    """Delete the entire LangGraph checkpoint thread, including writes/blobs."""

    def delete(self, session_id: str) -> None: ...


class InterviewDeletionError(RuntimeError):
    """Checkpoint removal failed; the owner record remains deny-all."""


class InterviewDeletionService:
    def __init__(
        self,
        *, owners: InterviewOwnershipService,
        checkpoints: InterviewCheckpointDeletionPort,
    ) -> None:
        self._owners = owners
        self._checkpoints = checkpoints

    def delete_owned(
        self, *, session_id: str, principal: VerifiedInterviewPrincipal
    ) -> None:
        """Must run inside owners.operation() to serialize other API operations."""
        if not self._owners.begin_delete(session_id=session_id, principal=principal):
            raise InterviewAccessDenied("Interview session not found.")
        self._purge(session_id)

    def sweep(
        self, *, cutoff: int, limit: int = 100
    ) -> int:
        """Recover interrupted erasures and expire old sessions.

        Caller holds owners.operation(); this prevents authenticated API writes
        from racing removal. An interrupted batch leaves deny-all tombstones
        marked deleting and can safely be retried.
        """
        self._owners.mark_expired_before(cutoff=cutoff, limit=limit)
        pending = self._owners.pending_deletions(limit=limit)
        for session_id in pending:
            self._purge(session_id)
        return len(pending)

    def _purge(self, session_id: str) -> None:
        try:
            self._checkpoints.delete(session_id)
            self._owners.finish_delete(session_id=session_id)
        except Exception as exc:
            # Keep the deny-all deletion marker for operator retry even if
            # the checkpoint is gone but ownership finalization fails.
            raise InterviewDeletionError("interview erasure failed") from exc
