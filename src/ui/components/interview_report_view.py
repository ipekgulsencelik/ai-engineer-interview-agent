"""End-of-interview report view: radar chart, market alignment, plan.

Vega-Lite has no radar mark, so the radar is drawn from polar coordinates
computed here and layered in Altair (no extra charting dependency).
"""

from __future__ import annotations

import math
from typing import Any

import altair as alt
import streamlit as st

CATEGORY_LABELS = {
    "llm_fundamentals": "LLM fundamentals",
    "prompt_engineering": "Prompt engineering",
    "rag": "RAG",
    "vector_databases": "Vector DBs",
    "langchain_agents": "Agents",
    "mlops": "MLOps",
    "evaluation": "Evaluation",
    "fine_tuning": "Fine-tuning",
}
RINGS = (2.5, 5.0, 7.5, 10.0)
LABEL_RADIUS = 12.0


def label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category.replace("_", " "))


def _point(index: int, count: int, radius: float) -> tuple[float, float]:
    # First axis at 12 o'clock, clockwise.
    angle = math.pi / 2 - 2 * math.pi * index / count
    return round(radius * math.cos(angle), 4), round(radius * math.sin(angle), 4)


def radar_rows(categories: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Plot rows: closed polygons for your scores (asked areas only) and
    market demand, rings, spokes and axis labels."""
    count = len(categories)
    rows: dict[str, list[dict[str, Any]]] = {"series": [], "rings": [], "spokes": [], "labels": []}
    asked = [i for i, c in enumerate(categories) if c["average_score"] is not None]
    for series, value, indices in (
        # Your polygon joins the asked areas only: an unasked area is unknown,
        # not a score of 0 (its axis label says "not asked").
        ("Your score", lambda c: c["average_score"] or 0.0, asked),
        ("Market demand (x10)", lambda c: c["market_weight"] * 10, list(range(count))),
    ):
        closed = [*indices, indices[0]] if len(indices) > 2 else indices
        for order, index in enumerate(closed):
            category = categories[index]
            x, y = _point(index, count, value(category))
            rows["series"].append(
                {
                    "series": series,
                    "order": order,
                    "x": x,
                    "y": y,
                    "area": label(category["category"]),
                    "value": round(value(category), 2),
                }
            )
    for ring in RINGS:
        for order, index in enumerate([*range(count), 0]):
            x, y = _point(index, count, ring)
            rows["rings"].append({"ring": ring, "order": order, "x": x, "y": y})
    for index, category in enumerate(categories):
        x, y = _point(index, count, 10.0)
        rows["spokes"] += [
            {"spoke": index, "order": 0, "x": 0.0, "y": 0.0},
            {"spoke": index, "order": 1, "x": x, "y": y},
        ]
        lx, ly = _point(index, count, LABEL_RADIUS)
        asked = category["average_score"] is not None
        rows["labels"].append(
            {"x": lx, "y": ly, "text": label(category["category"]) + ("" if asked else " (not asked)")}
        )
    return rows


def radar_chart(categories: list[dict[str, Any]]) -> alt.LayerChart:
    rows = radar_rows(categories)
    scale = alt.Scale(domain=[-14, 14])
    x = alt.X("x:Q", scale=scale, axis=None)
    y = alt.Y("y:Q", scale=scale, axis=None)
    grey = alt.value("#c8c8c8")
    rings = alt.Chart(alt.Data(values=rows["rings"])).mark_line(strokeWidth=0.6).encode(
        x=x, y=y, detail="ring:N", order="order:Q", color=grey
    )
    spokes = alt.Chart(alt.Data(values=rows["spokes"])).mark_line(strokeWidth=0.6).encode(
        x=x, y=y, detail="spoke:N", order="order:Q", color=grey
    )
    series = alt.Chart(alt.Data(values=rows["series"]))
    color = alt.Color(
        "series:N",
        scale=alt.Scale(domain=["Your score", "Market demand (x10)"], range=["#2f6fdf", "#e0892b"]),
        legend=alt.Legend(orient="bottom", title=None),
    )
    lines = series.mark_line(strokeWidth=2).encode(
        x=x,
        y=y,
        order="order:Q",
        color=color,
        strokeDash=alt.condition(
            alt.datum.series == "Your score", alt.value([1, 0]), alt.value([5, 4])
        ),
    )
    points = series.mark_point(filled=True, size=55).encode(
        x=x,
        y=y,
        color=color,
        tooltip=[alt.Tooltip("area:N"), alt.Tooltip("series:N"), alt.Tooltip("value:Q", format=".1f")],
    )
    labels = alt.Chart(alt.Data(values=rows["labels"])).mark_text(fontSize=12).encode(
        x=x, y=y, text="text:N"
    )
    return alt.layer(rings, spokes, lines, points, labels).properties(height=430)


def _change(value: float | None) -> str:
    if value is None:
        return ""
    arrow = "↑" if value > 0 else "↓" if value < 0 else "→"
    return f" ({arrow} {value:+.1f} vs. your last interview)"


def render_report(report: dict[str, Any]) -> None:
    alignment = report["market_alignment"]
    cols = st.columns(3)
    cols[0].metric("Overall", f"{report['overall_score']:.1f}/10" if report["overall_score"] is not None else "–")
    cols[1].metric(
        "Market alignment",
        f"{alignment:.0f}/100" if alignment is not None else "–",
        help="Your average score weighted by how often job postings ask for each area, "
        "over the areas this interview covered.",
    )
    cols[2].metric(
        "Market coverage",
        f"{report['market_coverage']:.0%}",
        help="Share of the total market demand that this interview's questions covered.",
    )
    source = (
        "share of recent job postings (JobIntel)"
        if report["market_source"] == "job_postings"
        else "default estimate; run JobIntel for measured demand"
    )
    st.caption(f"Market demand: {source}.")

    st.altair_chart(radar_chart(report["categories"]), use_container_width=True)

    if report["strengths"]:
        st.write("**Strengths:** " + ", ".join(label(c) for c in report["strengths"]) + ".")

    st.subheader("Development plan")
    if not report["plan"]:
        st.success("No area below 7/10 in this interview. Try a higher level next time.")
        return
    for rank, item in enumerate(report["plan"], start=1):
        name = label(item["category"])
        if item["kind"] == "weak":
            change = None
            if item["previous_score"] is not None and item["score"] is not None:
                change = round(item["score"] - item["previous_score"], 2)
            headline = f"{rank}. {name}: {item['score']:.1f}/10{_change(change)}"
        else:
            headline = f"{rank}. {name}: not covered in this interview"
        with st.expander(headline, expanded=rank == 1):
            st.write(f"Asked for in **{item['market_weight']:.0%}** of job postings.")
            if item["study_keywords"]:
                st.write("Your answers missed: " + ", ".join(f"`{k}`" for k in item["study_keywords"]))
            if item["market_skills"]:
                st.write("Employers ask for: " + ", ".join(f"`{k}`" for k in item["market_skills"]))
            for question in item["follow_up_questions"]:
                st.write(f"Practise: _{question}_")
            if item["kind"] == "untested":
                st.caption("Start an interview focused on this area to measure it.")
