"""The annotation tool saves blind, resumable, per-annotator scores."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
APP = str(ROOT / "src/evaluation/phase2/annotate_app.py")


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch) -> Path:
    target = tmp_path / "phase2"
    target.mkdir()
    shutil.copy(ROOT / "data/evaluation/phase2/samples.json", target / "samples.json")
    monkeypatch.setenv("PHASE2_DATA_DIR", str(target))
    return target


def test_scores_are_saved_and_tool_moves_to_next_sample(data_dir: Path) -> None:
    at = AppTest.from_file(APP, default_timeout=10).run()
    assert any("annotator id" in i.value for i in at.info)

    at.sidebar.text_input[0].input("rater-a").run()
    first_question = at.subheader[0].value
    at.slider[0].set_value(8.0)
    at.slider[1].set_value(6.0)
    at.slider[2].set_value(9.0)
    at.button[0].click().run()

    assert not at.exception
    saved = json.loads((data_dir / "annotations/rater-a.json").read_text(encoding="utf-8"))
    assert len(saved["scores"]) == 1
    (score,) = saved["scores"].values()
    assert (score["technical_accuracy"], score["depth"], score["communication"]) == (8.0, 6.0, 9.0)
    assert at.subheader[0].value != first_question  # moved on


def test_annotator_never_sees_evaluator_or_intent_fields(data_dir: Path) -> None:
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.sidebar.text_input[0].input("rater-b").run()

    page = " ".join(
        [m.value for m in at.markdown] + [c.value for c in at.caption] + [i.value for i in at.info]
    ).lower()
    for hidden in ("intended_tier", "case_type", "keyword_stuffed", "confident_wrong", "evaluator score", "llm score"):
        assert hidden not in page
    # The caption shows level and category only, never the intended quality.
    assert all(t not in at.caption[0].value for t in ("weak", "medium", "strong"))


def test_real_names_are_rejected(data_dir: Path) -> None:
    at = AppTest.from_file(APP, default_timeout=10).run()
    at.sidebar.text_input[0].input("Jane Doe").run()

    assert at.error and "pseudonym" in at.error[0].value


def test_annotators_see_different_orders() -> None:
    from src.evaluation.phase2.annotate_app import annotator_order
    from src.evaluation.phase2.dataset import Phase2Store

    samples = Phase2Store(ROOT / "data/evaluation/phase2").load_samples()
    a = [s.sample_id for s in annotator_order(samples, "rater-a")]
    b = [s.sample_id for s in annotator_order(samples, "rater-b")]
    assert sorted(a) == sorted(b) and a != b
