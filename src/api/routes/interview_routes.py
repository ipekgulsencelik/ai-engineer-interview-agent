from __future__ import annotations

import secrets
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from src.api.dependencies.interview_dependencies import (
    InterviewGraphDependency,
    InterviewOwnershipDependency,
    MarketSourceDependency,
)
from src.api.dependencies.auth_dependencies import CurrentUser
from src.api.schemas.interview.session_schemas import (
    CategoryScore,
    EvaluationView,
    InterviewProgress,
    InterviewSummaryResponse,
    QuestionView,
    SelectionView,
    StartInterviewRequest,
    StartInterviewResponse,
    SubmitAnswerRequest,
    SubmitAnswerResponse,
    TurnView,
)
from src.application.graph.interview_graph import (
    InterviewGraphRunner,
    InterviewNotFoundError,
)
from src.application.services.interview_session_service import (
    InterviewSession,
    InterviewSessionError,
)
from src.application.auth.auth_service import User
from src.domain.entities.question import Question
from src.infrastructure.persistence.app_database import InterviewOwnership
from src.domain.results.evaluation_result import EvaluationResult

router = APIRouter(
    prefix="/interview",
    tags=["Interview"],
)


@router.post(
    "/sessions",
    response_model=StartInterviewResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_interview(
    request: StartInterviewRequest,
    graph: InterviewGraphDependency,
    market_source: MarketSourceDependency,
    user: CurrentUser,
    owners: InterviewOwnershipDependency,
) -> StartInterviewResponse:
    """Start an adaptive interview (a LangGraph thread) and return its first question."""
    session_id = secrets.token_urlsafe(16)
    owners.assign(session_id=session_id, user_id=user.id, at=datetime.now(UTC))
    try:
        step = graph.start(
            session_id=session_id,
            starting_level=request.starting_level.value,
            cv_skills=request.cv_skills,
            focus_categories=request.focus_categories,
            max_questions=request.max_questions,
        )
    except InterviewSessionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, f"Invalid interview settings: {exc}") from exc
    assert step.next_question is not None
    return StartInterviewResponse(
        session_id=session_id,
        progress=_progress(step.session),
        question=_question_view(
            step.next_question,
            selection=_selection(graph, step.session, step.next_question, market_source),
        ),
    )


@router.post(
    "/sessions/{session_id}/answers",
    response_model=SubmitAnswerResponse,
)
def submit_answer(
    session_id: str,
    request: SubmitAnswerRequest,
    graph: InterviewGraphDependency,
    market_source: MarketSourceDependency,
    user: CurrentUser,
    owners: InterviewOwnershipDependency,
) -> SubmitAnswerResponse:
    """Resume the interview graph with the answer; return the grade and next question."""
    _require_owner(owners, session_id, user)
    try:
        step = graph.answer(session_id, request.answer)
    except InterviewNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview session not found.") from exc
    except InterviewSessionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    assert step.evaluation is not None
    return SubmitAnswerResponse(
        evaluation=_evaluation_view(step.evaluation),
        level_before=step.level_before or str(step.session.current_level),
        level_after=step.level_after or str(step.session.current_level),
        progress=_progress(step.session),
        next_question=(
            _question_view(
                step.next_question,
                selection=_selection(graph, step.session, step.next_question, market_source),
            )
            if step.next_question
            else None
        ),
    )


@router.get(
    "/sessions/{session_id}",
    response_model=InterviewSummaryResponse,
)
def get_interview(
    session_id: str,
    graph: InterviewGraphDependency,
    market_source: MarketSourceDependency,
    user: CurrentUser,
    owners: InterviewOwnershipDependency,
) -> InterviewSummaryResponse:
    """Return progress, per-category scores and the answered turns."""
    _require_owner(owners, session_id, user)
    try:
        session = graph.session(session_id)
    except InterviewNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview session not found.") from exc

    by_category: dict[str, list[float]] = defaultdict(list)
    for turn in session.turns:
        by_category[str(turn.question.category)].append(turn.evaluation.score)

    scores = session.scores
    pending = session.pending_question
    return InterviewSummaryResponse(
        session_id=session_id,
        progress=_progress(session),
        current_question=(
            _question_view(pending, selection=_selection(graph, session, pending, market_source))
            if pending
            else None
        ),
        average_score=round(sum(scores) / len(scores), 2) if scores else None,
        categories=sorted(
            (
                CategoryScore(
                    category=category,
                    average_score=round(sum(values) / len(values), 2),
                    answered=len(values),
                )
                for category, values in by_category.items()
            ),
            key=lambda item: item.average_score,
        ),
        turns=[
            TurnView(
                question=_question_view(turn.question),
                answer=turn.answer,
                evaluation=_evaluation_view(turn.evaluation),
                level_after=str(turn.level_after),
            )
            for turn in session.turns
        ],
    )


def _require_owner(owners: InterviewOwnership, session_id: str, user: User) -> None:
    # 404, not 403: other users' interview ids must not be confirmable.
    if owners.owner_of(session_id) != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview session not found.")


def _progress(session: InterviewSession) -> InterviewProgress:
    return InterviewProgress(
        current_level=str(session.current_level),
        answered=len(session.turns),
        max_questions=session.max_questions,
        finished=session.is_finished,
    )


def _selection(
    graph: InterviewGraphRunner,
    session: InterviewSession,
    question: Question,
    market_source: str,
) -> SelectionView | None:
    breakdown = graph.service.explain(session, question)
    if not all(hasattr(breakdown, f) for f in ("market", "cv_gap", "level_fit", "final_score")):
        return None
    return SelectionView(
        market=breakdown.market,
        cv_gap=breakdown.cv_gap,
        level_fit=breakdown.level_fit,
        final_score=breakdown.final_score,
        market_source=market_source,  # type: ignore[arg-type]
    )


def _question_view(question: Question, *, selection: SelectionView | None = None) -> QuestionView:
    return QuestionView(
        id=question.id,
        text=question.text,
        category=str(question.category),
        level=str(question.level),
        question_type=str(question.question_type),
        difficulty=question.difficulty,
        selection=selection,
    )


def _evaluation_view(evaluation: EvaluationResult) -> EvaluationView:
    return EvaluationView(
        score=evaluation.score,
        technical_accuracy=evaluation.technical_accuracy,
        depth=evaluation.depth,
        communication=evaluation.communication,
        feedback=evaluation.feedback,
        missing_keywords=list(evaluation.metadata.missing_keywords),
        follow_up_question=evaluation.metadata.follow_up_question,
        rubric_version=evaluation.metadata.rubric_version,
    )
