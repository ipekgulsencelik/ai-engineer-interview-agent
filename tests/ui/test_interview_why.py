"""The 'why this question' caption never presents a prior as measured data."""

from __future__ import annotations

import pytest

pytest.importorskip("streamlit")

from src.ui.pages.interview_page import InterviewPage  # noqa: E402

BASE = {"market": 0.8, "cv_gap": 0.0, "level_fit": 1.0, "final_score": 0.55}


def test_measured_weight_is_shown_as_share_of_postings() -> None:
    text = InterviewPage._why({**BASE, "market_source": "job_postings"})
    assert "80% of recent job postings" in text


def test_prior_weight_is_not_shown_as_a_percentage_of_postings() -> None:
    text = InterviewPage._why({**BASE, "market_source": "question_bank_prior"})
    assert "job postings" not in text and "80%" not in text
    assert "default estimate" in text
