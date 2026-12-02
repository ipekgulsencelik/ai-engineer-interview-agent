"""Bounded admission of authenticated candidate processing work.

Only verified, trusted identities may be passed to this application service.
The policy controls resource admission, NOT authorization of stored records.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from src.application.security.interview_ownership import VerifiedInterviewPrincipal


class CandidateOperation(str, Enum):
    CV = "cv"
    EVALUATION = "evaluation"
    RETRIEVAL = "retrieval"
    VOICE_TRANSCRIPTION = "voice_transcription"
    VOICE_SPEECH = "voice_speech"


@dataclass(frozen=True, slots=True)
class CandidateAdmissionPolicy:
    user_inflight: int
    tenant_inflight: int
    user_per_window: int
    tenant_per_window: int
    window_seconds: int = 3600
    lease_seconds: int = 600

    def __post_init__(self) -> None:
        values = (
            self.user_inflight,
            self.tenant_inflight,
            self.user_per_window,
            self.tenant_per_window,
            self.window_seconds,
            self.lease_seconds,
        )
        if any(type(value) is not int or value <= 0 for value in values):
            raise ValueError("admission policy limits must be positive integers")
        if self.tenant_inflight < self.user_inflight:
            raise ValueError("tenant inflight must not be below user inflight")


CANDIDATE_POLICIES: dict[CandidateOperation, CandidateAdmissionPolicy] = {
    CandidateOperation.CV: CandidateAdmissionPolicy(2, 8, 8, 40),
    CandidateOperation.EVALUATION: CandidateAdmissionPolicy(3, 12, 60, 300),
    CandidateOperation.RETRIEVAL: CandidateAdmissionPolicy(5, 20, 180, 800),
    # One transcription per spoken answer (local Whisper or Groq quota).
    CandidateOperation.VOICE_TRANSCRIPTION: CandidateAdmissionPolicy(2, 8, 60, 300),
    # Question audio is cached; misses spend the TTS provider quota.
    CandidateOperation.VOICE_SPEECH: CandidateAdmissionPolicy(4, 16, 120, 600),
}


@dataclass(frozen=True, slots=True)
class CandidateAdmissionLease:
    lease_id: str


class CandidateAdmissionExceeded(RuntimeError):
    """Admission denied without invoking a PDF parser, retrieval or LLM."""

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Candidate request limit exceeded.")
        self.retry_after_seconds = max(1, retry_after_seconds)


class CandidateAdmissionUnavailable(RuntimeError):
    """Quota storage unavailable: the caller must reject work, not bypass."""


class CandidateAdmissionPort(Protocol):
    def acquire(
        self,
        *,
        principal: VerifiedInterviewPrincipal,
        operation: CandidateOperation,
        policy: CandidateAdmissionPolicy,
    ) -> CandidateAdmissionLease: ...

    def release(self, *, lease: CandidateAdmissionLease) -> None: ...


class CandidateAdmissionService:
    """Application orchestration with injectable atomic repository and policy."""

    def __init__(
        self,
        repository: CandidateAdmissionPort,
        policies: dict[CandidateOperation, CandidateAdmissionPolicy] | None = None,
    ) -> None:
        self._repository = repository
        self._policies = dict(CANDIDATE_POLICIES if policies is None else policies)

    def admit(
        self, *, principal: VerifiedInterviewPrincipal, operation: CandidateOperation
    ) -> CandidateAdmissionLease:
        if not isinstance(principal, VerifiedInterviewPrincipal):
            raise CandidateAdmissionUnavailable("A verified identity is required")
        try:
            policy = self._policies[operation]
        except (KeyError, TypeError) as exc:
            raise CandidateAdmissionUnavailable("Unsupported candidate workload") from exc
        return self._repository.acquire(
            principal=principal, operation=operation, policy=policy
        )

    def release(self, lease: CandidateAdmissionLease) -> None:
        self._repository.release(lease=lease)
