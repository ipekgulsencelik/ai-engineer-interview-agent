"""Offline candidate profile extraction from CV text.

Used when no LLM is configured, and as the fallback when the LLM extractor
fails. Skills are the skill-taxonomy terms found in the text; the level comes
from stated years of experience or, failing that, the span of work dates.
Levels follow PROJECT_CONTEXT.md section 6: JR 0-2 years, MID 2-4, SENIOR 4+.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

from src.application.ports.skill_extractor import SkillExtractor
from src.domain.policies.experience_level_policy import level_for_years
from src.domain.skills.skill_taxonomy import find_skills_in_text
from src.domain.value_objects.candidate_profile import CandidateProfile

MAX_PLAUSIBLE_YEARS = 45.0

_STATED_YEARS = re.compile(
    r"(\d{1,2}(?:[.,]\d)?)\s*\+?\s*(?:years?|yrs?|yıl)(?:\s+of)?(?:\s+\w+){0,3}?\s+(?:experience|deneyim)",
    re.IGNORECASE,
)
_YEAR_RANGE = re.compile(
    r"\b((?:19|20)\d{2})\s*(?:-|–|—|to)\s*((?:19|20)\d{2}|present|current|now|today|halen|günümüz)\b",
    re.IGNORECASE,
)


def estimate_years_of_experience(text: str, *, today: date | None = None) -> float:
    """Stated "N years experience" wins; else the span covered by date ranges."""
    stated = [
        float(match.replace(",", "."))
        for match in _STATED_YEARS.findall(text)
    ]
    stated = [years for years in stated if years <= MAX_PLAUSIBLE_YEARS]
    if stated:
        return max(stated)

    current_year = (today or date.today()).year
    spans = []
    for start, end in _YEAR_RANGE.findall(text):
        end_year = current_year if not end.isdigit() else int(end)
        if int(start) <= end_year <= current_year:
            spans.append((int(start), end_year))
    if not spans:
        return 0.0
    # Union of ranges, so overlapping jobs are not double-counted.
    covered: set[int] = set()
    for start, end in spans:
        covered.update(range(start, end))
    return float(min(len(covered), MAX_PLAUSIBLE_YEARS))


class KeywordSkillExtractor(SkillExtractor):
    def __init__(self, *, today: Callable[[], date] = date.today) -> None:
        self._today = today

    def extract_candidate_profile(self, *, cv_text: str) -> CandidateProfile:
        if not isinstance(cv_text, str) or not cv_text.strip():
            raise ValueError("cv_text cannot be empty.")

        found = find_skills_in_text(cv_text)
        skills = sorted({alias for aliases in found.values() for alias in aliases})
        years = estimate_years_of_experience(cv_text, today=self._today())

        return CandidateProfile(
            detected_level=level_for_years(years),
            skills=tuple(skills),
            years_of_experience=years,
            summary="Extracted offline by keyword matching.",
        )
