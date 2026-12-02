"""Script body for the report AppTests (imported inside the app function)."""

from __future__ import annotations

CATEGORIES = [
    ("llm_fundamentals", 9.0, 0.8, 7.0),
    ("prompt_engineering", 6.5, 0.7, None),
    ("rag", 4.0, 0.9, 6.0),
    ("vector_databases", None, 0.75, None),
    ("langchain_agents", 8.0, 0.9, None),
    ("mlops", None, 0.65, None),
    ("evaluation", 7.5, 0.7, None),
    ("fine_tuning", None, 0.5, None),
]

REPORT = {
    "session_id": "s1",
    "market_source": "job_postings",
    "overall_score": 7.0,
    "market_alignment": 72.4,
    "market_coverage": 0.69,
    "strengths": ["llm_fundamentals", "langchain_agents"],
    "categories": [
        {
            "category": c,
            "average_score": s,
            "answered": 0 if s is None else 1,
            "market_weight": w,
            "previous_score": p,
            "change": None if s is None or p is None else s - p,
        }
        for c, s, w, p in CATEGORIES
    ],
    "plan": [
        {
            "category": "rag",
            "kind": "weak",
            "priority": 0.54,
            "score": 4.0,
            "market_weight": 0.9,
            "previous_score": 6.0,
            "study_keywords": ["reranking", "chunking"],
            "market_skills": ["langgraph", "ragas"],
            "follow_up_questions": ["How would you evaluate retrieval quality?"],
        },
        {
            "category": "vector_databases",
            "kind": "untested",
            "priority": 0.375,
            "score": None,
            "market_weight": 0.75,
            "previous_score": None,
            "study_keywords": [],
            "market_skills": [],
            "follow_up_questions": [],
        },
    ],
}


def render(report: dict | None = None) -> None:
    from src.ui.components.interview_report_view import render_report

    render_report(report or REPORT)
