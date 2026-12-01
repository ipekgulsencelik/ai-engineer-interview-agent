"""Category-level CV gap analysis through the skill taxonomy."""

from __future__ import annotations

import pytest

from src.application.services.cv_gap_analysis_service import CVGapAnalysisService
from src.domain.enums.level import Level
from src.domain.value_objects.candidate_profile import CandidateProfile


def analyze(skills=(), weak=()):
    return CVGapAnalysisService().analyze(
        profile=CandidateProfile(
            detected_level=Level.MID,
            skills=tuple(skills),
            weak_skills=tuple(weak),
        )
    )


def test_aliases_map_to_interview_categories() -> None:
    result = analyze(["LangGraph", "Retrieval-Augmented Generation", "Pinecone", "Docker"])

    assert set(result.matched_skills) == {
        "langchain_agents",
        "rag",
        "vector_databases",
        "mlops",
    }
    assert result.alignment_score == 0.5
    assert dict(result.evidence)["langchain_agents"] == ("LangGraph",)


def test_missing_categories_are_recommended_by_market_priority() -> None:
    result = analyze(["LangChain", "RAG"])

    assert result.missing_skills[:2] == ("llm_fundamentals", "vector_databases")
    assert result.recommended_focus_areas == result.missing_skills
    assert "fine_tuning" == result.missing_skills[-1]


def test_self_reported_weak_skills_come_first() -> None:
    result = analyze(["RAG", "LoRA", "Docker"], weak=["LoRA"])

    assert result.recommended_focus_areas[0] == "fine_tuning"
    assert "fine_tuning" in result.matched_skills


def test_unrelated_skills_cover_nothing() -> None:
    result = analyze(["Excel", "Accounting", "storage systems"])

    assert result.matched_skills == ()
    assert result.alignment_score == 0.0
    assert len(result.missing_skills) == 8


def test_invalid_profile_is_rejected_by_real_validator() -> None:
    with pytest.raises(TypeError):
        CVGapAnalysisService().analyze(
            profile=object(),  # type: ignore[arg-type]
        )
