from __future__ import annotations

import sys
from collections.abc import Callable
from functools import cached_property
from typing import Literal

from src.application.parsers.candidate_profile_response_parser import (
    CandidateProfileResponseParser,
)
from src.application.ports.cv_text_extractor import CVTextExtractor
from src.application.ports.llm_client import LLMClient
from src.application.ports.skill_extractor import SkillExtractor
from src.application.services.cv_analysis_orchestration_service import (
    CVAnalysisOrchestrationService,
)
from src.application.services.cv_gap_analysis_service import (
    CVGapAnalysisService,
)
from src.config.settings import settings
from src.infrastructure.containers.base_container import BaseContainer
from src.infrastructure.extractors.fallback_skill_extractor import (
    FallbackSkillExtractor,
)
from src.infrastructure.extractors.groq_skill_extractor import GroqSkillExtractor
from src.infrastructure.extractors.keyword_skill_extractor import (
    KeywordSkillExtractor,
)
from src.infrastructure.prompting.cv_skill_extraction_prompt_builder import (
    DefaultCVSkillExtractionPromptBuilder,
)


class CVContainer(BaseContainer):
    """
    CV analysis dependency container.

    With an LLM client, skills are extracted by the LLM and fall back to the
    offline keyword extractor on failure; without one, offline only.
    """

    def __init__(
        self,
        *,
        llm_client: LLMClient | None = None,
        market_ranking: Callable[[], tuple[str, ...] | None] | None = None,
        parser_backend: Literal["local", "isolated_experimental"] = "local",
    ) -> None:
        if parser_backend not in {"local", "isolated_experimental"}:
            raise ValueError("Unsupported CV parser backend")
        if parser_backend == "isolated_experimental":
            if settings.ENV.strip().lower() not in {
                "development", "dev", "local", "test", "testing"
            }:
                raise RuntimeError("Experimental CV parsing is development-only")
            if sys.platform != "linux":
                raise RuntimeError("Experimental CV parsing requires Linux")
        self._llm_client = llm_client
        self._market_ranking = market_ranking
        self._parser_backend = parser_backend

    @cached_property
    def cv_text_extractor(self) -> CVTextExtractor:
        if self._parser_backend == "isolated_experimental":
            from src.infrastructure.cv.isolated_cv_text_extractor import (
                IsolatedCVTextExtractor,
            )

            return IsolatedCVTextExtractor()
        # Imported lazily: pdfplumber is only needed when a CV is uploaded.
        from src.infrastructure.cv.pdfplumber_cv_text_extractor import (
            PdfPlumberCVTextExtractor,
        )

        return PdfPlumberCVTextExtractor()

    @cached_property
    def cv_gap_analysis_service(self) -> CVGapAnalysisService:
        return CVGapAnalysisService(market_ranking=self._market_ranking)

    @cached_property
    def skill_extractor(self) -> SkillExtractor:
        offline = KeywordSkillExtractor()
        if self._llm_client is None:
            return offline
        return FallbackSkillExtractor(
            primary=GroqSkillExtractor(
                llm_client=self._llm_client,
                prompt_builder=DefaultCVSkillExtractionPromptBuilder(),
                response_parser=CandidateProfileResponseParser(),
            ),
            fallback=offline,
        )

    @cached_property
    def cv_analysis_orchestration_service(self) -> CVAnalysisOrchestrationService:
        return CVAnalysisOrchestrationService(
            cv_text_extractor=self.cv_text_extractor,
            skill_extractor=self.skill_extractor,
            gap_analysis_service=self.cv_gap_analysis_service,
        )
