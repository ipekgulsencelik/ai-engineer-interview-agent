"""Phase 2 baseline: human agreement and human-evaluator alignment.

Inputs: samples, per-annotator human scores, one evaluator's scores.
Output: a plain dict (also written as JSON) and docs/evaluation.md.

Targets (PROJECT_CONTEXT 17, decisions 13-14):
- inter-annotator agreement: kappa >= 0.6 (here: quadratic-weighted kappa,
  averaged over annotator pairs)
- human-evaluator alignment: kappa >= 0.6
- Faz 3 trigger: human-evaluator Pearson r < 0.75 -> fine-tune the evaluator
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from itertools import combinations
from statistics import mean
from typing import Any

from src.evaluation.phase2 import statistics as st
from src.evaluation.phase2.dataset import RubricScore, Sample

AGREEMENT_TARGET = 0.6
PHASE3_PEARSON_THRESHOLD = 0.75
MIN_ANNOTATORS = 3
MIN_ANNOTATED_SAMPLES = 30


def _round(value: float | None, digits: int = 3) -> float | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return round(value, digits)


def _alignment(human: Sequence[float], other: Sequence[float]) -> dict[str, Any]:
    if len(human) < 3:
        return {"n": len(human)}
    p = st.pearson(human, other)
    s = st.spearman(human, other)
    return {
        "n": len(human),
        "pearson_r": _round(p.r),
        "pearson_p": _round(p.p_value, 6),
        "pearson_ci95": [_round(p.ci_low), _round(p.ci_high)] if p.ci_low is not None else None,
        "spearman_rho": _round(s.r),
        "weighted_kappa": _round(st.quadratic_weighted_kappa(human, other)),
        "band_kappa": _round(st.band_kappa(human, other)),
        "band_agreement": _round(st.band_agreement(human, other)),
        "mae": _round(st.mean_absolute_error(human, other), 2),
        "mean_difference": _round(st.mean_difference(human, other), 2),
    }


def compute_baseline(
    *,
    samples: Sequence[Sample],
    annotations: dict[str, dict[str, RubricScore]],
    evaluator_name: str,
    evaluator_scores: dict[str, RubricScore],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    by_id = {s.sample_id: s for s in samples}
    annotators = sorted(a for a, scores in annotations.items() if scores)

    # Samples scored by every annotator: agreement must compare like with like.
    complete = [
        sid for sid in by_id if annotators and all(sid in annotations[a] for a in annotators)
    ]
    consensus = {
        sid: mean(annotations[a][sid].overall for a in annotators) for sid in complete
    }

    report: dict[str, Any] = {
        "generated_at": now().isoformat(timespec="seconds"),
        "evaluator": evaluator_name,
        "samples": len(samples),
        "annotators": annotators,
        "fully_annotated_samples": len(complete),
        "evaluator_scored_samples": sum(1 for sid in by_id if sid in evaluator_scores),
    }

    # ------------------------------------------------ inter-annotator
    pairs = []
    for a, b in combinations(annotators, 2):
        shared = [sid for sid in by_id if sid in annotations[a] and sid in annotations[b]]
        if len(shared) >= 3:
            pairs.append(
                {
                    "pair": [a, b],
                    **_alignment(
                        [annotations[a][sid].overall for sid in shared],
                        [annotations[b][sid].overall for sid in shared],
                    ),
                }
            )
    mean_pair_kappa = (
        mean(p["weighted_kappa"] for p in pairs if p.get("weighted_kappa") is not None)
        if any(p.get("weighted_kappa") is not None for p in pairs)
        else None
    )
    fleiss = None
    if len(annotators) >= 2 and len(complete) >= 2:
        fleiss = st.fleiss_band_kappa(
            [[annotations[a][sid].overall for a in annotators] for sid in complete]
        )
    report["inter_annotator"] = {
        "pairs": pairs,
        "mean_weighted_kappa": _round(mean_pair_kappa),
        "fleiss_band_kappa": _round(fleiss),
        "interpretation": st.interpret_kappa(mean_pair_kappa) if mean_pair_kappa is not None else None,
        "meets_target": None if mean_pair_kappa is None else mean_pair_kappa >= AGREEMENT_TARGET,
    }

    # ------------------------------------------- human vs evaluator
    aligned = [sid for sid in complete if sid in evaluator_scores]
    human = [consensus[sid] for sid in aligned]
    model = [evaluator_scores[sid].overall for sid in aligned]
    alignment = _alignment(human, model)
    alignment["per_dimension"] = {
        dim: _alignment(
            [mean(getattr(annotations[a][sid], dim) for a in annotators) for sid in aligned],
            [getattr(evaluator_scores[sid], dim) for sid in aligned],
        )
        for dim in ("technical_accuracy", "depth", "communication")
    }
    report["human_vs_evaluator"] = alignment

    # ------------------------------------------------- breakdowns
    def breakdown(key: Callable[[Sample], str]) -> dict[str, Any]:
        groups: dict[str, list[str]] = defaultdict(list)
        for sid in aligned:
            groups[key(by_id[sid])].append(sid)
        return {
            name: {
                "n": len(ids),
                "human_mean": _round(mean(consensus[i] for i in ids), 2),
                "evaluator_mean": _round(mean(evaluator_scores[i].overall for i in ids), 2),
                "mae": _round(mean(abs(consensus[i] - evaluator_scores[i].overall) for i in ids), 2),
            }
            for name, ids in sorted(groups.items())
        }

    report["by_category"] = breakdown(lambda s: s.category)
    report["by_level"] = breakdown(lambda s: s.level)
    report["by_intended_tier"] = breakdown(lambda s: s.intended_tier)
    report["by_case_type"] = breakdown(lambda s: s.case_type)

    report["largest_disagreements"] = [
        {
            "sample_id": sid,
            "case_type": by_id[sid].case_type,
            "question": by_id[sid].question,
            "human": _round(consensus[sid], 2),
            "evaluator": _round(evaluator_scores[sid].overall, 2),
        }
        for sid in sorted(aligned, key=lambda i: -abs(consensus[i] - evaluator_scores[i].overall))[:8]
    ]

    # Evaluator against the author's intended quality: available before any
    # human labels exist. A sanity check of obvious weaknesses (e.g. keyword
    # stuffing), NOT a substitute for the human comparison above.
    def evaluator_only(key: Callable[[Sample], str]) -> dict[str, Any]:
        groups: dict[str, list[float]] = defaultdict(list)
        for sid, score in evaluator_scores.items():
            if sid in by_id:
                groups[key(by_id[sid])].append(score.overall)
        return {
            name: {
                "n": len(values),
                "evaluator_mean": _round(mean(values), 2),
                "evaluator_min": _round(min(values), 2),
                "evaluator_max": _round(max(values), 2),
            }
            for name, values in sorted(groups.items())
        }

    report["evaluator_vs_intended"] = {
        "by_intended_tier": evaluator_only(lambda s: s.intended_tier),
        "by_case_type": evaluator_only(lambda s: s.case_type),
    }

    report["decision"] = _decision(report)
    return report


def _decision(report: dict[str, Any]) -> dict[str, Any]:
    alignment = report["human_vs_evaluator"]
    reasons = []
    if len(report["annotators"]) < MIN_ANNOTATORS:
        reasons.append(f"needs {MIN_ANNOTATORS} annotators, has {len(report['annotators'])}")
    if report["fully_annotated_samples"] < MIN_ANNOTATED_SAMPLES:
        reasons.append(
            f"needs >= {MIN_ANNOTATED_SAMPLES} samples scored by every annotator, "
            f"has {report['fully_annotated_samples']}"
        )
    if report["inter_annotator"]["meets_target"] is False:
        reasons.append(
            "annotators disagree (kappa below 0.6): revise the rubric and re-score "
            "before judging the evaluator"
        )
    paired = alignment.get("n", 0)
    if paired < MIN_ANNOTATED_SAMPLES:
        # The evaluator may have failed on some samples (run_baseline keeps
        # going); a decision needs enough samples scored by humans AND it.
        reasons.append(
            f"needs >= {MIN_ANNOTATED_SAMPLES} samples scored by both humans and the "
            f"evaluator, has {paired}"
        )
    r = alignment.get("pearson_r")
    if r is None:
        reasons.append("no human-evaluator correlation available")

    if reasons:
        return {"status": "not_ready", "phase3_fine_tuning": None, "reasons": reasons}
    assert r is not None
    needs_fine_tuning = r < PHASE3_PEARSON_THRESHOLD
    return {
        "status": "ready",
        "phase3_fine_tuning": needs_fine_tuning,
        "reasons": [
            f"human-evaluator Pearson r = {r:.3f} "
            f"{'<' if needs_fine_tuning else '>='} {PHASE3_PEARSON_THRESHOLD} "
            f"-> {'run Faz 3 (fine-tune the evaluator)' if needs_fine_tuning else 'skip Faz 3; document in DECISIONS.md'}"
        ],
    }
