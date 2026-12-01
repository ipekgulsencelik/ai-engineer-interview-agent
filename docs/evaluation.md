# Evaluation baseline (Faz 2)

Generated 2026-12-01T17:09:08+00:00 by `python -m src.scripts.run_baseline` — evaluator **offline**.

## Decision

**Not ready** — the baseline cannot support a decision yet:

- needs 3 annotators, has 0
- needs >= 30 samples scored by every annotator, has 0
- needs >= 30 samples scored by both humans and the evaluator, has 0
- no human-evaluator correlation available

## Data

- 50 samples (`data/evaluation/phase2/samples.json`); candidate answers are synthetic, written to cover weak/medium/strong answers and adversarial cases.
- Annotators: none yet; 0 samples scored by all of them.
- Evaluator scored 50 samples.
- Scores use the decision-9 rubric on 0–10: overall = 0.40 technical + 0.35 depth + 0.25 communication, for humans and evaluator alike. The human score is the mean of the annotators.

## Inter-annotator agreement

Mean pairwise weighted kappa: **–** (n/a; target ≥ 0.6). Fleiss kappa on bands: –.

## Human vs evaluator

| Metric | Value |
|---|---|
| Samples | 0 |
| Pearson r | –, p = – |
| Spearman ρ | – |
| Weighted kappa (0–10) | – |
| Band kappa (weak/medium/strong) | – |
| Same band | – |
| Mean absolute error | – points |
| Mean difference (evaluator − human) | – points |

## Breakdowns

## Evaluator sanity check (no human labels)

Evaluator scores grouped by the answer quality the sample author intended. This shows obvious failure modes before annotation; it is not ground truth.

### By intended quality

| Group | n | Mean | Min | Max |
|---|---|---|---|---|
| weak | 14 | 2.45 | 0.5 | 5.5 |
| medium | 18 | 4.89 | 2.1 | 8.8 |
| strong | 18 | 8.39 | 5.8 | 10.0 |

### By case type

| Group | n | Mean | Min | Max |
|---|---|---|---|---|
| confident_wrong | 4 | 3.09 | 1.8 | 5.0 |
| keyword_stuffed | 2 | 5.44 | 5.4 | 5.5 |
| off_topic | 2 | 1.25 | 1.2 | 1.3 |
| prompt_injection | 1 | 2.41 | 2.4 | 2.4 |
| standard | 35 | 6.03 | 0.5 | 10.0 |
| terse_correct | 4 | 6.41 | 4.5 | 7.9 |
| verbose_shallow | 2 | 4.18 | 3.0 | 5.4 |

## Method notes

- Weighted kappa rounds scores to integers and weights disagreements quadratically; unweighted kappa on an 11-point scale treats 8 vs 9 like 1 vs 9 and is not reported.
- Bands are the level-transition thresholds (≤ 4 weak, ≥ 8 strong): band kappa shows whether humans and evaluator agree on what moves a candidate's level.
- 50 samples give a wide confidence interval for r; read it before acting on the point value.
