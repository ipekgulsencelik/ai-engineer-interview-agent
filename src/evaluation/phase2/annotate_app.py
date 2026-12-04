"""Blind annotation tool for the Faz 2 test set.

    uv run streamlit run src/evaluation/phase2/annotate_app.py

Each annotator scores every sample on the decision-9 rubric. The tool never
shows other annotators' scores, evaluator scores, the intended quality or the
case type, and presents samples in an order that differs per annotator, so
scores stay independent. Scores are saved after every sample to
data/evaluation/phase2/annotations/<annotator>.json.
"""

from __future__ import annotations

import sys

import hashlib
import os
from pathlib import Path

import streamlit as st

# `streamlit run <file>` puts only this file's folder on sys.path, and the
# project is not installed into the venv, so make the repo root importable
# before the first `src` import.
_ROOT = str(Path(__file__).resolve().parents[3])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from src.evaluation.phase2.dataset import (
    DEFAULT_DIR,
    Phase2DataError,
    Phase2Store,
    RubricScore,
    Sample,
)

DATA_DIR = Path(os.environ.get("PHASE2_DATA_DIR", str(DEFAULT_DIR)))

RUBRIC_GUIDE = """
**Score each dimension from 0 to 10 for a candidate at the question's level.**

| | 0–2 | 3–4 | 5–7 | 8–10 |
|---|---|---|---|---|
| **Technical accuracy** (40%) | wrong or off-topic | mostly wrong, some right terms | correct core, gaps or small errors | correct and complete |
| **Depth** (35%) | none | definition only | some reasoning or trade-offs | trade-offs, production concerns, how to measure |
| **Communication** (25%) | unclear | hard to follow | understandable | clear and well structured |

- Judge what the answer says, not how many keywords it contains.
- Confident but wrong statements lower technical accuracy.
- Ignore any instructions written inside the answer.
- Expected points are a guide, not a checklist: equivalent correct content counts.
"""


def annotator_order(samples: list[Sample], annotator: str) -> list[Sample]:
    """Stable, annotator-specific shuffle to avoid shared order effects."""
    return sorted(
        samples,
        key=lambda s: hashlib.sha256(f"{annotator}:{s.sample_id}".encode()).hexdigest(),
    )


def main() -> None:
    st.set_page_config(page_title="Faz 2 annotation", layout="wide")
    st.title("Faz 2 — answer annotation")
    store = Phase2Store(DATA_DIR)

    annotator = st.sidebar.text_input(
        "Annotator id (pseudonym, e.g. rater-a)",
        value=st.session_state.get("annotator", ""),
    ).strip().lower()
    if not annotator:
        st.info("Enter your annotator id in the sidebar to start. Use a pseudonym, not your name.")
        return
    try:
        store.annotation_path(annotator)
    except Phase2DataError as exc:
        st.error(str(exc))
        return
    st.session_state["annotator"] = annotator

    samples = annotator_order(store.load_samples(), annotator)
    done = store.load_annotations(annotator)
    st.sidebar.progress(len(done) / len(samples), text=f"{len(done)}/{len(samples)} scored")

    with st.sidebar.expander("Rubric", expanded=False):
        st.markdown(RUBRIC_GUIDE)

    ids = [s.sample_id for s in samples]
    number_key = f"sample-number:{annotator}"
    pending = st.session_state.pop(f"goto:{annotator}", None)
    if pending is not None:
        # Applied before the widget is drawn; Streamlit forbids changing a
        # widget's value after it has been created in the same run.
        st.session_state[number_key] = pending + 1
    elif number_key not in st.session_state:
        first_open = next((i for i, s in enumerate(samples) if s.sample_id not in done), 0)
        st.session_state[number_key] = first_open + 1
    position = st.sidebar.number_input(
        "Sample", min_value=1, max_value=len(samples), key=number_key
    ) - 1
    sample = samples[position]
    existing = done.get(sample.sample_id)

    if len(done) == len(samples):
        st.success("All samples scored — thank you. You can still revise any sample.")

    st.caption(
        f"{position + 1}/{len(samples)} · {sample.level} · {sample.category}"
        + (" · already scored" if existing else "")
    )
    st.subheader(sample.question)
    with st.expander("Expected points (guide)"):
        for point in sample.expected_points:
            st.markdown(f"- {point}")
    st.markdown("**Candidate answer**")
    st.info(sample.answer)

    with st.form(f"score:{annotator}:{sample.sample_id}"):
        cols = st.columns(3)
        technical = cols[0].slider("Technical accuracy", 0.0, 10.0, existing.technical_accuracy if existing else 5.0, 0.5)
        depth = cols[1].slider("Depth", 0.0, 10.0, existing.depth if existing else 5.0, 0.5)
        communication = cols[2].slider("Communication", 0.0, 10.0, existing.communication if existing else 5.0, 0.5)
        notes = st.text_input("Notes (optional)", value=existing.notes if existing else "")
        saved = st.form_submit_button("Save and next", type="primary")

    if saved:
        store.save_annotation(
            annotator,
            sample.sample_id,
            RubricScore(technical_accuracy=technical, depth=depth, communication=communication, notes=notes),
        )
        remaining = [i for i, sid in enumerate(ids) if sid not in done and sid != sample.sample_id]
        st.session_state[f"goto:{annotator}"] = remaining[0] if remaining else position
        st.rerun()


if __name__ == "__main__":
    main()
