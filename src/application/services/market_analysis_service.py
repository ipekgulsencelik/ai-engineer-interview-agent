"""JobIntel analysis: postings -> demand per interview category.

For each of the eight interview categories, mention_rate is the share of
postings whose text names at least one of the category's skills (skill
taxonomy, the same one CV analysis uses). That share becomes the category's
market weight in question selection: "68% of recent postings ask for RAG"
reads directly as weight 0.68.

Trend compares the rate with the previous snapshot; changes smaller than
TREND_THRESHOLD (5 percentage points) are "stable".
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta

from src.domain.market.market_snapshot import (
    CategoryDemand,
    JobPosting,
    MarketSnapshot,
    Trend,
)
from src.domain.skills.skill_taxonomy import INTERVIEW_CATEGORIES, find_skills_in_text

DEFAULT_WINDOW_DAYS = 30
TREND_THRESHOLD = 0.05
TOP_SKILLS_PER_CATEGORY = 5


class NoPostingsError(ValueError):
    pass


class MarketAnalysisService:
    def analyze(
        self,
        postings: Sequence[JobPosting],
        *,
        now: datetime,
        window_days: int = DEFAULT_WINDOW_DAYS,
        previous: MarketSnapshot | None = None,
    ) -> MarketSnapshot:
        recent = self._recent_unique(postings, now=now, window_days=window_days)
        if not recent:
            raise NoPostingsError(
                f"No postings from the last {window_days} days to analyse."
            )

        mentions: Counter[str] = Counter()
        skill_counts: dict[str, Counter[str]] = {str(c): Counter() for c in INTERVIEW_CATEGORIES}
        for posting in recent:
            found = find_skills_in_text(f"{posting.title}\n{posting.description}")
            for category, skills in found.items():
                key = str(category)
                if key not in skill_counts:
                    continue
                mentions[key] += 1
                skill_counts[key].update(set(skills))

        total = len(recent)
        categories = []
        for category in INTERVIEW_CATEGORIES:
            key = str(category)
            rate = round(mentions[key] / total, 4)
            before = previous.demand(key) if previous else None
            categories.append(
                CategoryDemand(
                    category=key,
                    mention_rate=rate,
                    postings=mentions[key],
                    trend=self._trend(rate, before.mention_rate if before else None),
                    previous_rate=before.mention_rate if before else None,
                    top_skills=tuple(
                        skill for skill, _ in skill_counts[key].most_common(TOP_SKILLS_PER_CATEGORY)
                    ),
                )
            )

        return MarketSnapshot(
            updated_at=now,
            posting_count=total,
            window_days=window_days,
            sources=tuple(sorted({p.source for p in recent})),
            categories=tuple(categories),
        )

    @staticmethod
    def _recent_unique(
        postings: Sequence[JobPosting],
        *,
        now: datetime,
        window_days: int,
    ) -> list[JobPosting]:
        """Postings inside the window (undated ones count), duplicates removed.

        The same job is often reposted or listed on several boards; it is
        identified by its normalised title + description.
        """
        cutoff = (now - timedelta(days=window_days)).date()
        seen: set[str] = set()
        unique = []
        for posting in postings:
            if posting.posted_on is not None and posting.posted_on < cutoff:
                continue
            fingerprint = hashlib.sha256(
                re.sub(r"\W+", " ", f"{posting.title} {posting.description}".lower())
                .strip()
                .encode()
            ).hexdigest()
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            unique.append(posting)
        return unique

    @staticmethod
    def _trend(rate: float, previous_rate: float | None) -> Trend:
        if previous_rate is None:
            return Trend.NEW
        # Compare in rounded percentage points: 0.60 - 0.55 is 0.0499... in
        # binary floating point and must still count as a 5-point rise.
        delta_points = round((rate - previous_rate) * 100, 6)
        threshold_points = round(TREND_THRESHOLD * 100, 6)
        if delta_points >= threshold_points:
            return Trend.UP
        if -delta_points >= threshold_points:
            return Trend.DOWN
        return Trend.STABLE
