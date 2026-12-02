from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from src.api.schemas.evaluation.enums import QuestionLevel

MAX_ANSWER_CHARS = 8000


class StartInterviewRequest(BaseModel):
    starting_level: QuestionLevel = QuestionLevel.JR
    cv_skills: list[str] = Field(default_factory=list, max_length=100)
    focus_categories: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Interview categories to prioritise, e.g. the CV gap "
        "(recommended_focus_areas from /cv/analyze).",
    )
    max_questions: int = Field(default=15, ge=1, le=40)
    review_due: bool = Field(
        default=False,
        description="Start with the questions due for spaced-repetition review "
        "(GET /interview/reviews), then continue adaptively. Requires sign-in.",
    )


class SubmitAnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)


class SelectionView(BaseModel):
    """Why the question was chosen: the decision-8 formula components."""

    market: float
    cv_gap: float
    level_fit: float
    final_score: float
    # Where `market` comes from: measured share of job postings (JobIntel) or
    # the question bank's default prior when JobIntel has not run.
    market_source: Literal["job_postings", "question_bank_prior"]


class QuestionView(BaseModel):
    id: str
    text: str
    category: str
    level: str
    question_type: str
    difficulty: int
    selection: SelectionView | None = None
    # True when asked again by the spaced-repetition schedule.
    review: bool = False


class EvaluationView(BaseModel):
    score: float
    technical_accuracy: float
    depth: float
    communication: float
    feedback: str
    missing_keywords: list[str]
    follow_up_question: str | None
    rubric_version: str


class InterviewProgress(BaseModel):
    current_level: str
    answered: int
    max_questions: int
    finished: bool


class StartInterviewResponse(BaseModel):
    session_id: str
    progress: InterviewProgress
    question: QuestionView


class SubmitAnswerResponse(BaseModel):
    evaluation: EvaluationView
    level_before: str
    level_after: str
    progress: InterviewProgress
    next_question: QuestionView | None


class CategoryScore(BaseModel):
    category: str
    average_score: float
    answered: int


class TurnView(BaseModel):
    question: QuestionView
    answer: str
    evaluation: EvaluationView
    level_after: str


class InterviewSummaryResponse(BaseModel):
    session_id: str
    progress: InterviewProgress
    # The question waiting for an answer, so a client can resume after a
    # restart or browser refresh. None when the interview is finished.
    current_question: QuestionView | None = None
    average_score: float | None
    categories: list[CategoryScore]
    turns: list[TurnView]


class InterviewHistoryItem(BaseModel):
    session_id: str
    started_at: datetime
    finished: bool
    answered: int
    max_questions: int
    final_level: str
    average_score: float | None
    category_scores: dict[str, float]


class InterviewHistoryResponse(BaseModel):
    interviews: list[InterviewHistoryItem]


class CategoryPointView(BaseModel):
    session_id: str
    started_at: datetime
    average_score: float


class CategoryProgressView(BaseModel):
    category: str
    first_score: float
    latest_score: float
    change: float
    trend: Literal["improving", "declining", "steady", "single"]
    points: list[CategoryPointView]


class InterviewProgressResponse(BaseModel):
    sessions_with_answers: int
    categories: list[CategoryProgressView]
    weakest_categories: list[str]


class ReviewItemView(BaseModel):
    question_id: str
    category: str
    question: str
    last_score: float
    # When the interview with the last attempt started (one-second resolution).
    last_answered_at: datetime
    attempts: int
    # Consecutive passing attempts (>= 7/10) at the end of the history.
    streak: int
    due_at: datetime


class ReviewPlanResponse(BaseModel):
    now: datetime
    due: list[ReviewItemView]
    upcoming: list[ReviewItemView]
    graduated: int
    next_due_at: datetime | None


class ReportCategoryView(BaseModel):
    category: str
    average_score: float | None
    answered: int
    # Share of job postings asking for the category (or the bank prior), 0..1.
    market_weight: float
    # Latest score in the owner's earlier interviews; None if unknown.
    previous_score: float | None = None
    change: float | None = None


class PlanItemView(BaseModel):
    category: str
    # weak: scored below 7/10 here; untested: in demand but not asked.
    kind: Literal["weak", "untested"]
    priority: float  # market_weight x score gap
    score: float | None
    market_weight: float
    previous_score: float | None = None
    study_keywords: list[str]  # key points the answers missed, most frequent first
    market_skills: list[str]  # skills job postings ask for in this category
    follow_up_questions: list[str]


class InterviewReportResponse(BaseModel):
    session_id: str
    market_source: Literal["job_postings", "question_bank_prior"]
    overall_score: float | None
    # Demand-weighted average score over the covered categories, 0..100.
    market_alignment: float | None
    # Share of total market demand this interview covered, 0..1.
    market_coverage: float
    strengths: list[str]
    categories: list[ReportCategoryView]
    plan: list[PlanItemView]
