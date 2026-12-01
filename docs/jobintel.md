# JobIntel

JobIntel turns job postings into the market weights the interview uses
(decision 2: a separate agent, communicating only through a JSON file).

```
data/market_data/job_postings.json   (you, not committed)
            │  python -m src.scripts.run_job_intel
            ▼
data/market_data/question_weights.json   latest demand per category (committed)
data/market_data/job_trends_history.json one entry per run (committed)
            │  read by the API, reloaded when the file changes
            ▼
question selection: market term (0.50) · CV gap order · /api/v1/market · UI
```

## 1. Collect postings

Copy recent "AI Engineer" postings (LinkedIn, Indeed, company career pages)
into `data/market_data/job_postings.json`. Start from the format in
`job_postings.example.json`; its three entries are **synthetic** and only show
the fields:

```json
{
  "postings": [
    {
      "title": "AI Engineer",
      "description": "full ad text…",
      "posted_on": "2026-11-28",
      "source": "linkedin",
      "url": "https://…"
    }
  ]
}
```

- `title` and `description` matter; at least one is required.
- `posted_on` (YYYY-MM-DD) is optional; undated postings always count.
- 30–100 postings give stable percentages; with 10, one posting moves a
  category by 10 points.
- The file is git-ignored: ad text may be copyrighted and may contain recruiter
  names or e-mails. Remove contact details when you paste.

Automated collection with JobSpy (decision 10) can write the same file later;
nothing downstream changes.

## 2. Run it

```bash
uv run python -m src.scripts.run_job_intel            # last 30 days
uv run python -m src.scripts.run_job_intel --days 14
```

It prints demand per category and writes the two output files. Run it weekly;
the API picks up new weights without a restart.

## 3. What the numbers mean

For each of the eight interview categories, **weight = share of postings that
mention at least one of the category's skills** (the skill taxonomy in
`src/domain/skills/skill_taxonomy.py`, shared with CV analysis).
"RAG 0.68" reads as "68 % of recent postings ask for RAG".

- Duplicates (same title and text, e.g. reposts) are counted once.
- A category counts once per posting, however often it is mentioned.
- `trend` compares with the previous run: ±5 percentage points or more is
  `up`/`down`, otherwise `stable`; the first run is `new`.
- `top_skills` lists the terms that matched most often.

## 4. Where it is used

- **Question selection:** every question's `market_weight` becomes its
  category's weight (`MarketWeightedQuestionRepository`). Without
  `question_weights.json` the bank's per-category priors are used.
- **CV analysis:** gaps are listed in order of market demand.
- **`GET /api/v1/market`:** demand, trends and freshness.
- **UI:** demand next to each CV gap. A warning appears when the data is
  missing or older than 7 days (`stale`); the interview still runs.

## Limits

- Keyword matching: "agent" in "user agent" would count. The taxonomy uses
  word boundaries and specific terms to keep this rare.
- Generic cloud terms (AWS, Docker, monitoring) are frequent in ads, so MLOps
  demand tends to be high.
- An LLM-based extractor (Groq) can be added behind the same analysis
  service when keyword matching proves too coarse.
