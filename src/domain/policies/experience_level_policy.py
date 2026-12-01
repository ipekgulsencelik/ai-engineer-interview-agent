from __future__ import annotations

from src.domain.enums.level import Level

# PROJECT_CONTEXT.md section 6: JR 0-2 years, MID 2-4 years, SENIOR 4+ years.
MID_MIN_YEARS = 2.0
SENIOR_MIN_YEARS = 4.0


def level_for_years(years: float) -> Level:
    if years >= SENIOR_MIN_YEARS:
        return Level.SENIOR
    if years >= MID_MIN_YEARS:
        return Level.MID
    return Level.JR


def parse_level(value: object) -> Level | None:
    """Lenient level parsing for model output: 'mid', 'Senior', 'jr' ..."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    aliases = {"JUNIOR": "JR", "MIDDLE": "MID", "MID-LEVEL": "MID", "SR": "SENIOR"}
    normalized = aliases.get(normalized, normalized)
    try:
        return Level(normalized)
    except ValueError:
        return None
