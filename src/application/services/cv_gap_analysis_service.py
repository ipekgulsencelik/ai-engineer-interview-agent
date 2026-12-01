from __future__ import annotations

from src.application.validators.cv_gap_analysis_service_validator import (
    CVGapAnalysisServiceValidator,
)
from src.domain.enums.question_category import QuestionCategory
from src.domain.results.cv_gap_analysis_result import (
    CVGapAnalysisResult,
)
from src.domain.scoring.cv_alignment_score_calculator import (
    CVAlignmentScoreCalculator,
)
from src.domain.skills.skill_taxonomy import (
    INTERVIEW_CATEGORIES,
    categorize_skills,
)
from src.domain.value_objects.candidate_profile import (
    CandidateProfile,
)

C = QuestionCategory

# Order in which gaps are recommended, highest market demand first. Mirrors
# the question bank's market_weight priors until JobIntel provides live
# weights (question_weights.json).
MARKET_PRIORITY: tuple[QuestionCategory, ...] = (
    C.RAG,
    C.LANGCHAIN_AGENTS,
    C.LLM_FUNDAMENTALS,
    C.VECTOR_DATABASES,
    C.PROMPT_ENGINEERING,
    C.EVALUATION,
    C.MLOPS,
    C.FINE_TUNING,
)


class CVGapAnalysisService:
    """
    Category-level CV gap analysis.

    A category is covered when at least one CV skill maps to it through the
    skill taxonomy. Missing categories plus categories of self-reported weak
    skills become the recommended interview focus, weak skills first.
    """

    def analyze(
        self,
        *,
        profile: CandidateProfile,
    ) -> CVGapAnalysisResult:
        CVGapAnalysisServiceValidator.validate_profile(
            profile=profile,
        )

        covered = categorize_skills(profile.skills)
        weak = categorize_skills(profile.weak_skills)

        matched = [c for c in INTERVIEW_CATEGORIES if c in covered]
        missing = [c for c in MARKET_PRIORITY if c not in covered]
        weak_but_listed = [c for c in MARKET_PRIORITY if c in weak and c in covered]

        focus = [*weak_but_listed, *missing]

        return CVGapAnalysisResult(
            matched_skills=tuple(str(c) for c in matched),
            missing_skills=tuple(str(c) for c in missing),
            alignment_score=CVAlignmentScoreCalculator.calculate(
                matched_count=len(matched),
                required_count=len(INTERVIEW_CATEGORIES),
            ),
            recommended_focus_areas=tuple(str(c) for c in focus),
            evidence=tuple((str(c), covered[c]) for c in matched),
        )
