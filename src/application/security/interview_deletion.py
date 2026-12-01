"""Owner-authorized, recoverable two-phase interview erasure."""

from __future__ import annotations

from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class InterviewSweepResult:
    marked: int
    erased: int
    failed: int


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
    ) -> InterviewSweepResult:
        """Erase healthy sessions even if an older deletion keeps failing.

        Failed sessions remain denied and receive higher retry counts, so a
        permanently failing oldest session cannot starve the queue.
        Caller must hold owners.operation().
        """
        marked = self._owners.mark_expired_before(cutoff=cutoff, limit=limit)
        pending = self._owners.pending_deletions(limit=limit)
        erased = 0
        failed = 0
        for session_id in pending:
            try:
                self._purge(session_id)
            except InterviewDeletionError:
                failed += 1
            else:
                erased += 1
        return InterviewSweepResult(marked=marked, erased=erased, failed=failed)

    def _purge(self, session_id: str) -> None:
        try:
            self._checkpoints.delete(session_id)
            self._owners.finish_delete(session_id=session_id)
        except Exception as exc:
            # Keep the deny-all deletion marker; prioritize other sessions
            # ahead of repeatedly failing records during later sweeps.
            try:
                self._owners.record_delete_failure(session_id=session_id)
            except Exception as tracking_exc:
                raise InterviewDeletionError(
                    "interview erasure retry tracking failed"
                ) from tracking_exc
            raise InterviewDeletionError("interview erasure failed") from exc
