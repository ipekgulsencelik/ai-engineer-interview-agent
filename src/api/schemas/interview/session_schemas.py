from __future__ import annotations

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
