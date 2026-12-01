"""Render the Phase 2 baseline as docs/evaluation.md."""

from __future__ import annotations

from typing import Any


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _alignment_rows(a: dict[str, Any]) -> list[str]:
    ci = a.get("pearson_ci95")
    ci_text = f" (95% CI {_fmt(ci[0], 2)}–{_fmt(ci[1], 2)})" if ci and ci[0] is not None else ""
    return [
        "| Metric | Value |",
        "|---|---|",
        f"| Samples | {a.get('n', 0)} |",
        f"| Pearson r | {_fmt(a.get('pearson_r'))}{ci_text}, p = {_fmt(a.get('pearson_p'), 4)} |",
        f"| Spearman ρ | {_fmt(a.get('spearman_rho'))} |",
        f"| Weighted kappa (0–10) | {_fmt(a.get('weighted_kappa'))} |",
        f"| Band kappa (weak/medium/strong) | {_fmt(a.get('band_kappa'))} |",
        f"| Same band | {_fmt(a.get('band_agreement'), 2)} |",
        f"| Mean absolute error | {_fmt(a.get('mae'), 2)} points |",
        f"| Mean difference (evaluator − human) | {_fmt(a.get('mean_difference'), 2)} points |",
    ]


def _table(title: str, groups: dict[str, Any]) -> list[str]:
    if not groups:
        return []
    lines = [f"### {title}", "", "| Group | n | Human | Evaluator | MAE |", "|---|---|---|---|---|"]
    for name, g in groups.items():
        lines.append(
            f"| {name} | {g['n']} | {_fmt(g['human_mean'], 2)} | {_fmt(g['evaluator_mean'], 2)} | {_fmt(g['mae'], 2)} |"
        )
    return [*lines, ""]


def render_markdown(report: dict[str, Any]) -> str:
    decision = report["decision"]
    inter = report["inter_annotator"]
    lines = [
        "# Evaluation baseline (Faz 2)",
        "",
        f"Generated {report['generated_at']} by `python -m src.scripts.run_baseline` "
        f"— evaluator **{report['evaluator']}**.",
        "",
        "## Decision",
        "",
    ]
    if decision["status"] == "ready":
        verdict = "**Run Faz 3** (fine-tune the evaluator)" if decision["phase3_fine_tuning"] else "**Skip Faz 3**"
        lines.append(f"{verdict}: {decision['reasons'][0]}.")
    else:
        lines.append("**Not ready** — the baseline cannot support a decision yet:")
        lines.append("")
        lines.extend(f"- {reason}" for reason in decision["reasons"])
    lines += [
        "",
        "## Data",
        "",
        f"- {report['samples']} samples (`data/evaluation/phase2/samples.json`); candidate answers "
        "are synthetic, written to cover weak/medium/strong answers and adversarial cases.",
        f"- Annotators: {', '.join(report['annotators']) or 'none yet'}; "
        f"{report['fully_annotated_samples']} samples scored by all of them.",
        f"- Evaluator scored {report['evaluator_scored_samples']} samples.",
        "- Scores use the decision-9 rubric on 0–10: overall = 0.40 technical + 0.35 depth "
        "+ 0.25 communication, for humans and evaluator alike. The human score is the mean of the annotators.",
        "",
        "## Inter-annotator agreement",
        "",
        f"Mean pairwise weighted kappa: **{_fmt(inter['mean_weighted_kappa'])}** "
        f"({inter['interpretation'] or 'n/a'}; target ≥ 0.6). "
        f"Fleiss kappa on bands: {_fmt(inter['fleiss_band_kappa'])}.",
        "",
    ]
    if inter["pairs"]:
        lines += ["| Pair | n | Weighted kappa | Band kappa | Pearson r | MAE |", "|---|---|---|---|---|---|"]
        for p in inter["pairs"]:
            lines.append(
                f"| {' / '.join(p['pair'])} | {p['n']} | {_fmt(p.get('weighted_kappa'))} | "
                f"{_fmt(p.get('band_kappa'))} | {_fmt(p.get('pearson_r'))} | {_fmt(p.get('mae'), 2)} |"
            )
        lines.append("")

    alignment = report["human_vs_evaluator"]
    lines += ["## Human vs evaluator", "", *_alignment_rows(alignment), ""]
    per_dim = alignment.get("per_dimension", {})
    if any(v.get("pearson_r") is not None for v in per_dim.values()):
        lines += ["| Dimension | Pearson r | Weighted kappa | MAE |", "|---|---|---|---|"]
        for dim, v in per_dim.items():
            lines.append(f"| {dim} | {_fmt(v.get('pearson_r'))} | {_fmt(v.get('weighted_kappa'))} | {_fmt(v.get('mae'), 2)} |")
        lines.append("")

    lines += ["## Breakdowns", ""]
    lines += _table("By intended answer quality", report["by_intended_tier"])
    lines += _table("By case type (adversarial cases)", report["by_case_type"])
    lines += _table("By category", report["by_category"])
    lines += _table("By level", report["by_level"])

    if report["largest_disagreements"]:
        lines += ["## Largest disagreements", "", "| Sample | Case | Human | Evaluator | Question |", "|---|---|---|---|---|"]
        for d in report["largest_disagreements"]:
            lines.append(
                f"| {d['sample_id']} | {d['case_type']} | {_fmt(d['human'], 1)} | {_fmt(d['evaluator'], 1)} | {d['question']} |"
            )
        lines.append("")

    sanity = report.get("evaluator_vs_intended", {})
    if sanity.get("by_case_type"):
        lines += [
            "## Evaluator sanity check (no human labels)",
            "",
            "Evaluator scores grouped by the answer quality the sample author intended. "
            "This shows obvious failure modes before annotation; it is not ground truth.",
            "",
        ]
        for title, heading in (
            ("by_intended_tier", "By intended quality"),
            ("by_case_type", "By case type"),
        ):
            lines += [f"### {heading}", "", "| Group | n | Mean | Min | Max |", "|---|---|---|---|---|"]
            order = ("weak", "medium", "strong") if title == "by_intended_tier" else tuple(sanity[title])
            for name in order:
                g = sanity[title].get(name)
                if g:
                    lines.append(
                        f"| {name} | {g['n']} | {_fmt(g['evaluator_mean'], 2)} | "
                        f"{_fmt(g['evaluator_min'], 1)} | {_fmt(g['evaluator_max'], 1)} |"
                    )
            lines.append("")

    lines += [
        "## Method notes",
        "",
        "- Weighted kappa rounds scores to integers and weights disagreements quadratically; "
        "unweighted kappa on an 11-point scale treats 8 vs 9 like 1 vs 9 and is not reported.",
        "- Bands are the level-transition thresholds (≤ 4 weak, ≥ 8 strong): band kappa shows "
        "whether humans and evaluator agree on what moves a candidate's level.",
        "- 50 samples give a wide confidence interval for r; read it before acting on the point value.",
        "",
    ]
    return "\n".join(lines)
