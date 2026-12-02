"""Faz 2 statistics, decision logic, report and CLI.

Annotations here are generated test fixtures in a temp directory; they are not
human data and never touch data/evaluation/phase2/annotations.
"""

from __future__ import annotations

import json
import math
import random
import shutil
from pathlib import Path

import pytest

pytest.importorskip("scipy")

from src.evaluation.phase2 import statistics as st  # noqa: E402
from src.evaluation.phase2.baseline import compute_baseline  # noqa: E402
from src.evaluation.phase2.dataset import Phase2DataError, Phase2Store, RubricScore  # noqa: E402
from src.evaluation.phase2.report import render_markdown  # noqa: E402
from src.scripts.run_baseline import main  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- statistics


def test_fleiss_band_kappa_matches_hand_computation() -> None:
    # bands per item: [w,w,w] [s,s,s] [w,m,s] [m,m,s]  -> kappa = 0.3617
    items = [[1, 2, 3], [9, 9, 10], [2, 6, 9], [5, 6, 9]]
    assert st.fleiss_band_kappa(items) == pytest.approx(0.36170, abs=1e-4)


def test_perfect_agreement_and_chance_level() -> None:
    scores = [float(i % 11) for i in range(40)]
    assert st.quadratic_weighted_kappa(scores, scores) == pytest.approx(1.0)
    assert st.band_kappa(scores, scores) == pytest.approx(1.0)
    rng = random.Random(0)
    noise = [rng.uniform(0, 10) for _ in range(400)]
    other = [rng.uniform(0, 10) for _ in range(400)]
    assert abs(st.quadratic_weighted_kappa(noise, other)) < 0.15


def test_weighted_kappa_rewards_near_misses_unlike_bands() -> None:
    human = [8.0, 8.0, 8.0, 3.0, 3.0, 3.0, 6.0, 6.0]
    near = [7.5, 7.5, 7.5, 4.5, 4.5, 4.5, 6.0, 6.0]  # off by ~1, crosses bands
    assert st.quadratic_weighted_kappa(human, near) > 0.8
    assert st.band_kappa(human, near) < 0.5


def test_pearson_confidence_interval_contains_r() -> None:
    rng = random.Random(1)
    x = [rng.uniform(0, 10) for _ in range(50)]
    y = [v + rng.gauss(0, 2) for v in x]
    result = st.pearson(x, y)
    assert result.ci_low < result.r < result.ci_high
    assert result.p_value < 0.001


def test_constant_scores_give_undefined_correlation_not_a_crash() -> None:
    assert math.isnan(st.pearson([5.0, 5.0, 5.0, 5.0], [1.0, 2.0, 3.0, 4.0]).r)


def test_rubric_overall_uses_decision_9_weights() -> None:
    assert RubricScore(technical_accuracy=10, depth=0, communication=0).overall == 4.0
    assert RubricScore(technical_accuracy=8, depth=6, communication=9).overall == pytest.approx(7.55)
    with pytest.raises(Phase2DataError):
        RubricScore(technical_accuracy=11, depth=5, communication=5)


# ------------------------------------------------------------ decision logic


def _store(tmp_path: Path) -> Phase2Store:
    target = tmp_path / "phase2"
    target.mkdir()
    shutil.copy(ROOT / "data/evaluation/phase2/samples.json", target / "samples.json")
    return Phase2Store(target)


def _annotate(store: Phase2Store, *, raters: int, noise: float, seed: int = 7) -> dict[str, float]:
    """Fixture raters: a latent quality per sample plus per-rater noise."""
    rng = random.Random(seed)
    tier = {"weak": 2.0, "medium": 5.0, "strong": 8.5}
    truth = {s.sample_id: tier[s.intended_tier] + rng.uniform(-1, 1) for s in store.load_samples()}
    for r in range(raters):
        for sid, q in truth.items():
            v = lambda: min(10.0, max(0.0, round((q + rng.gauss(0, noise)) * 2) / 2))  # noqa: E731
            store.save_annotation(
                f"rater-{chr(97 + r)}", sid, RubricScore(technical_accuracy=v(), depth=v(), communication=v())
            )
    return truth


def _evaluator(truth: dict[str, float], *, noise: float, seed: int = 3) -> dict[str, RubricScore]:
    rng = random.Random(seed)
    out = {}
    for sid, q in truth.items():
        v = min(10.0, max(0.0, q + rng.gauss(0, noise)))
        out[sid] = RubricScore(technical_accuracy=v, depth=v, communication=v)
    return out


def test_not_ready_without_enough_annotators(tmp_path: Path) -> None:
    store = _store(tmp_path)
    truth = _annotate(store, raters=2, noise=0.5)

    report = compute_baseline(
        samples=store.load_samples(),
        annotations=store.all_annotations(),
        evaluator_name="test",
        evaluator_scores=_evaluator(truth, noise=0.5),
    )

    assert report["decision"]["status"] == "not_ready"
    assert any("3 annotators" in r for r in report["decision"]["reasons"])
    assert report["inter_annotator"]["mean_weighted_kappa"] > 0.6  # still reported


def test_well_aligned_evaluator_skips_phase3(tmp_path: Path) -> None:
    store = _store(tmp_path)
    truth = _annotate(store, raters=3, noise=0.6)

    report = compute_baseline(
        samples=store.load_samples(),
        annotations=store.all_annotations(),
        evaluator_name="test",
        evaluator_scores=_evaluator(truth, noise=0.5),
    )

    assert report["inter_annotator"]["meets_target"] is True
    assert report["human_vs_evaluator"]["pearson_r"] >= 0.75
    assert report["decision"] == {**report["decision"], "status": "ready", "phase3_fine_tuning": False}


def test_poorly_aligned_evaluator_triggers_phase3(tmp_path: Path) -> None:
    store = _store(tmp_path)
    truth = _annotate(store, raters=3, noise=0.6)

    report = compute_baseline(
        samples=store.load_samples(),
        annotations=store.all_annotations(),
        evaluator_name="test",
        evaluator_scores=_evaluator(truth, noise=4.0),
    )

    assert report["human_vs_evaluator"]["pearson_r"] < 0.75
    assert report["decision"]["phase3_fine_tuning"] is True


def test_disagreeing_annotators_block_the_decision(tmp_path: Path) -> None:
    store = _store(tmp_path)
    truth = _annotate(store, raters=3, noise=5.0)

    report = compute_baseline(
        samples=store.load_samples(),
        annotations=store.all_annotations(),
        evaluator_name="test",
        evaluator_scores=_evaluator(truth, noise=0.5),
    )

    assert report["inter_annotator"]["meets_target"] is False
    assert report["decision"]["status"] == "not_ready"
    assert any("revise the rubric" in r for r in report["decision"]["reasons"])


def test_too_few_evaluator_scores_block_the_decision(tmp_path: Path) -> None:
    """Evaluator failures must not let a handful of pairs decide Faz 3."""
    store = _store(tmp_path)
    truth = _annotate(store, raters=3, noise=0.6)
    partial = dict(list(_evaluator(truth, noise=0.5).items())[:3])

    report = compute_baseline(
        samples=store.load_samples(),
        annotations=store.all_annotations(),
        evaluator_name="test",
        evaluator_scores=partial,
    )

    assert report["fully_annotated_samples"] == 50
    assert report["decision"]["status"] == "not_ready"
    assert any("both humans and the evaluator, has 3" in r for r in report["decision"]["reasons"])


def test_markdown_report_states_the_decision(tmp_path: Path) -> None:
    store = _store(tmp_path)
    truth = _annotate(store, raters=3, noise=0.6)
    report = compute_baseline(
        samples=store.load_samples(),
        annotations=store.all_annotations(),
        evaluator_name="test",
        evaluator_scores=_evaluator(truth, noise=0.5),
    )

    text = render_markdown(report)

    assert "**Skip Faz 3**" in text
    assert "## Inter-annotator agreement" in text and "rater-a / rater-b" in text
    assert "## Evaluator sanity check (no human labels)" in text


# ----------------------------------------------------------------------- CLI


def test_cli_scores_offline_and_writes_reports(tmp_path: Path, capsys) -> None:
    store = _store(tmp_path)
    report_dir = tmp_path / "reports"
    markdown = tmp_path / "evaluation.md"

    code = main(
        ["--data", str(store.directory), "--report-dir", str(report_dir), "--markdown", str(markdown)]
    )

    assert code == 0
    cached = json.loads((store.directory / "llm_scores/offline.json").read_text(encoding="utf-8"))
    assert len(cached["scores"]) == 50
    report = json.loads((report_dir / "baseline_offline.json").read_text(encoding="utf-8"))
    assert report["decision"]["status"] == "not_ready"
    assert report["evaluator_vs_intended"]["by_intended_tier"]["strong"]["evaluator_mean"] > (
        report["evaluator_vs_intended"]["by_intended_tier"]["weak"]["evaluator_mean"]
    )
    assert "**Not ready**" in markdown.read_text(encoding="utf-8")

    main(["--data", str(store.directory), "--report-dir", str(report_dir), "--markdown", str(markdown)])
    assert "0 new" in capsys.readouterr().out  # cached on the second run


def test_samples_file_is_balanced() -> None:
    samples = Phase2Store(ROOT / "data/evaluation/phase2").load_samples()
    assert len(samples) == 50
    assert len({s.question_id for s in samples}) == 50
    assert {s.intended_tier for s in samples} == {"weak", "medium", "strong"}
    assert len({s.category for s in samples}) == 8
    assert {s.level for s in samples} == {"JR", "MID", "SENIOR"}
