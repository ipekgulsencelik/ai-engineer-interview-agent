# Faz 2 — how to run the evaluation baseline

The baseline answers one question: **does the evaluator score answers the way
humans do?** The answer decides Faz 3 (decision 14): human–evaluator Pearson
r < 0.75 → fine-tune the evaluator; otherwise skip Faz 3 and record why.

## 1. Annotate (three people, independently)

Each annotator runs the tool on their own machine:

```bash
uv run streamlit run src/evaluation/phase2/annotate_app.py
```

- Enter a **pseudonym** (`rater-a`, `rater-b`, `rater-c`), not your name.
- Score all 50 answers on technical accuracy, depth and communication (0–10).
  The rubric is in the sidebar; read it once before starting.
- Do not discuss answers or scores until everyone is done. The tool never shows
  other annotators' or the evaluator's scores, and each annotator sees the
  samples in a different order.
- You can stop and continue later; every score is saved immediately to
  `data/evaluation/phase2/annotations/<pseudonym>.json`. Commit that file.

Expect about 45–60 minutes per annotator.

## 2. Run the baseline

```bash
uv run python -m src.scripts.run_baseline                    # offline evaluator
uv run python -m src.scripts.run_baseline --evaluator groq   # LLM evaluator (GROQ_API_KEY)
```

It writes `docs/evaluation.md` (human-readable report), `reports/phase2/baseline_<evaluator>.json`
and caches evaluator scores in `data/evaluation/phase2/llm_scores/`. The Groq run is
cached, so re-running the report costs nothing; use `--rescore` after changing the
prompt or model.

## 3. Read the result

1. **Inter-annotator agreement** (weighted kappa, target ≥ 0.6). If the humans do
   not agree, the evaluator cannot be validated: clarify the rubric, re-score, re-run.
2. **Human vs evaluator**: Pearson r with its 95% confidence interval, weighted
   kappa, band kappa (weak ≤ 4 / medium / strong ≥ 8, the level-change thresholds),
   and the mean difference (is the evaluator systematically generous?).
3. **Adversarial cases**: keyword stuffing, confident but wrong answers, prompt
   injection, verbose but shallow answers. A good evaluator scores these low.
4. **Decision**: the report states "Run Faz 3", "Skip Faz 3" or "Not ready" with
   the reason. Record the decision and the numbers in DECISIONS.md (decision 14).

## About the samples

`data/evaluation/phase2/samples.json` holds 50 candidate answers to bank
questions: 8 categories, 3 levels, weak/medium/strong answers and adversarial
cases. The answers are **synthetic**: they are the input to be scored, not
ground truth. `intended_tier` and `case_type` record what the author intended and
are used only in the analysis. Answers from real interview sessions can replace or
extend them later; keep the same format.
