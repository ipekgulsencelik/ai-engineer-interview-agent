from __future__ import annotations

from src.application.ports.skill_extractor import SkillExtractor
from src.domain.value_objects.candidate_profile import CandidateProfile
from src.shared.logging.logger import logger


class FallbackSkillExtractor(SkillExtractor):
    """Uses the primary (LLM) extractor; on any failure the offline one."""

    def __init__(self, *, primary: SkillExtractor, fallback: SkillExtractor) -> None:
        self._primary = primary
        self._fallback = fallback

    def extract_candidate_profile(self, *, cv_text: str) -> CandidateProfile:
        try:
            return self._primary.extract_candidate_profile(cv_text=cv_text)
        except Exception as exc:  # noqa: BLE001 - degrade to offline extraction
            logger.warning(
                "Primary skill extractor failed; using fallback.",
                error_type=type(exc).__name__,
            )
            return self._fallback.extract_candidate_profile(cv_text=cv_text)
