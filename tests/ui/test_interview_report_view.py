"""End-of-interview report view: radar geometry and rendered content."""

from __future__ import annotations

import math

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

from src.ui.components.interview_report_view import radar_chart, radar_rows  # noqa: E402
from tests.ui.report_app import REPORT  # noqa: E402


def test_radar_polygons_are_closed_and_scaled() -> None:
    rows = radar_rows(REPORT["categories"])
    mine = [r for r in rows["series"] if r["series"] == "Your score"]
    market = [r for r in rows["series"] if r["series"] != "Your score"]

    assert len(market) == 9  # 8 axes + closing point
    assert len(mine) == 6  # the 5 asked areas + closing point
    assert (mine[0]["x"], mine[0]["y"]) == (mine[-1]["x"], mine[-1]["y"])
    # First axis points up; its radius is the score.
    assert mine[0]["x"] == 0 and mine[0]["y"] == 9.0
    # rag (index 2 of 8) is a quarter turn clockwise: on the +x axis.
    rag = mine[2]
    assert rag["area"] == "RAG" and math.isclose(rag["x"], 4.0) and abs(rag["y"]) < 1e-6
    # Unasked areas are not drawn as a score of 0.
    assert "Vector DBs" not in {r["area"] for r in mine}
    assert math.isclose(math.hypot(market[0]["x"], market[0]["y"]), 8.0)  # 0.8 x 10
    assert any(label["text"] == "Vector DBs (not asked)" for label in rows["labels"])


def test_radar_chart_builds_a_vega_lite_spec() -> None:
    spec = radar_chart(REPORT["categories"]).to_dict()
    assert len(spec["layer"]) == 5


def _report() -> None:
    from tests.ui.report_app import render

    render()


def _perfect() -> None:
    from tests.ui.report_app import REPORT, render

    render({**REPORT, "plan": [], "market_source": "question_bank_prior"})


def test_report_shows_scores_alignment_and_the_plan() -> None:
    at = AppTest.from_function(_report, default_timeout=30).run()

    assert not at.exception
    assert [m.value for m in at.metric] == ["7.0/10", "72/100", "69%"]
    assert any("JobIntel" in c.value for c in at.caption)
    headlines = [e.label for e in at.expander]
    assert headlines[0] == "1. RAG: 4.0/10 (↓ -2.0 vs. your last interview)"
    assert headlines[1] == "2. Vector DBs: not covered in this interview"
    text = " ".join(m.value for m in at.markdown)
    assert "`reranking`" in text and "`langgraph`" in text and "90%" in text
    assert "How would you evaluate retrieval quality?" in text
    assert "Strengths:** LLM fundamentals, Agents" in text


def test_report_without_weak_areas_and_without_job_data() -> None:
    at = AppTest.from_function(_perfect, default_timeout=30).run()

    assert not at.exception
    assert any("No area below 7/10" in s.value for s in at.success)
    assert any("run JobIntel" in c.value for c in at.caption)
