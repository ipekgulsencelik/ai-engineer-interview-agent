# End-of-interview report (Phase 1, step 8)

> "Session sonunda kategori bazlı radar chart + piyasa uyum skoru + trend
> bazlı gelişim planı üretilir." (PROJECT_CONTEXT)

`GET /api/v1/interview/sessions/{session_id}/report` returns the report for
one interview, and the Interview page shows it when the interview ends.

## Contents

| Part | How it is computed |
| --- | --- |
| **Radar** | Average score per bank category (8 axes), drawn next to market demand ×10. Unasked areas are labelled "not asked" and left out of the score polygon (unknown, not 0). |
| **Market alignment** (0–100) | Average score weighted by market demand, over the categories this interview covered: `10 × Σ wᶜ·sᶜ / Σ wᶜ`. |
| **Market coverage** (0–1) | Share of total market demand this interview's questions covered. It is shown with the alignment: a high alignment on a narrow interview is weaker evidence. |
| **Strengths** | Categories scored ≥ 8/10. |
| **Development plan** | Up to 3 categories, ranked by `market demand × score gap`. |
| **Trend** | For signed-in owners, the change against the latest score in their earlier interviews. Anonymous demos have no history. |

How the development plan ranks categories:

- **Weak** (below 7/10): gap = `(10 − score) / 10`.
- **Not asked**: a fixed gap of 0.5. The demand is real, but the level is unknown.

Each item lists:

- the key points the answers missed, most frequent first (from the evaluator);
- the skills job postings ask for in that category (JobIntel `top_skills`);
- follow-up questions to practise.

Market demand comes from JobIntel (the share of recent postings) when
`question_weights.json` exists, and from the question bank's priors
otherwise. `market_source` says which one was used.

## Notes

- The report is computed on request from the interview checkpoint and is
  not stored. It changes if JobIntel data changes later.
- It is owner-scoped like the interview itself: `401` without sign-in, `404`
  for another owner's interview. It is on the production allowlist as an
  exact `GET` path.
- The radar is drawn with Altair layers from polar coordinates (Vega-Lite
  has no radar mark), so it needs no extra charting dependency.
- If the report call fails, the summary falls back to the per-category bar
  chart.
