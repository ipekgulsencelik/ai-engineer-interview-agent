# Question selection

How the interview picks the next question. Code:
`src/application/services/interview_session_service.py` (pool and rules) and
`src/domain/scoring/question_priority_scorer.py` (formula).

## 1. Hard rules build the candidate pool

Applied in order; each step only narrows the pool and is skipped if it would
leave it empty.

1. **No repeats** – questions already asked in the session are removed.
2. **Current level** – questions at the candidate's current level (JR / MID /
   SENIOR). The level changes by the average of the last 3 scores
   (≥ 8.0 up, ≤ 4.0 down, decision 7); the 3-answer window restarts after
   every change.
3. **Category rotation** – only categories asked the fewest times so far.
   Every one of the 8 categories is asked before any is repeated, so market
   weight cannot monopolise the interview.
4. **Semantic relevance** (optional) – if the Chroma index is available, the
   candidates retrieval considers relevant. If retrieval fails, the interview
   continues from the bank.

## 2. The priority formula ranks the pool (decision 8)

```
priority = 0.50 × market + 0.35 × cv_gap + 0.15 × level_fit
```

| Term | Value |
|---|---|
| `market` | share of recent job postings asking for the question's category (JobIntel, see `docs/jobintel.md`); the bank's per-category priors when JobIntel has not run. |
| `cv_gap` | **1.0** category missing from the CV or marked weak · **0.0** covered by the CV · **0.5** no CV information |
| `level_fit` | **1.0** same level · **0.5** adjacent · **0.0** two levels apart |

Consequences:

- A CV gap adds 0.35, which equals a market difference of 0.70. So a gap
  category is asked before a covered one unless the covered category is in
  far higher demand (e.g. 90 % vs 15 % of postings). With the bank priors
  (0.5–0.9) gaps always come first; with live JobIntel weights a rarely
  requested gap can wait behind a category almost every posting asks for.
  Gaps are ordered among themselves by market demand.
- Without a CV, market demand decides the order.
- Because the level is already a filter, `level_fit` mostly matters when the
  current level has no unasked questions left.

Every API question carries `selection` (`market`, `cv_gap`, `level_fit`,
`final_score`), and the UI shows why it was asked.

## Why diversity and fatigue are rules, not weights

An earlier scoring design added diversity (0.15) and fatigue (0.05) as
weights. Weighted, they can still lose to a high market score and let one
category repeat; as rules they are guaranteed. That keeps the formula to the
three signals of decision 8, each of which is explainable to the candidate.
