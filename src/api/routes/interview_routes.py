from __future__ import annotations

import secrets
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response, status

from src.api.dependencies.interview_dependencies import (
    InterviewAccessDependency,
    ServiceContainerDependency,
    InterviewGraphDependency,
    MarketSourceDependency,
)
from src.api.schemas.interview.session_schemas import (
    CategoryScore,
    EvaluationView,
    CategoryPointView,
    CategoryProgressView,
    InterviewHistoryItem,
    InterviewHistoryResponse,
    InterviewProgress,
    InterviewProgressResponse,
    InterviewReportResponse,
    PlanItemView,
    ReportCategoryView,
    InterviewSummaryResponse,
    QuestionView,
    ReviewItemView,
    ReviewPlanResponse,
    SelectionView,
    StartInterviewRequest,
    StartInterviewResponse,
    SubmitAnswerRequest,
    SubmitAnswerResponse,
    TurnView,
)
from src.application.security.interview_deletion import InterviewDeletionError
from src.application.security.interview_ownership import InterviewAccessDenied
from src.application.graph.interview_graph import (
    InterviewGraphRunner,
    InterviewNotFoundError,
)
from src.application.services.interview_progress import (
    OwnedSession,
    build_progress,
    started_at,
    summarize,
)
from src.application.services.interview_report import MarketDemand, build_report
from src.application.services.spaced_repetition import (
    ReviewItem,
    build_review_plan,
)
from src.application.services.interview_session_service import (
    InterviewSession,
    InterviewSessionError,
)
from src.domain.entities.question import Question
from src.domain.results.evaluation_result import EvaluationResult

HISTORY_LIMIT = 100
# The review schedule needs the oldest weak attempts too, so it does not share
# the history display limit; it reads up to the ownership repository maximum.
REVIEW_SESSION_LIMIT = 500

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
    access: InterviewAccessDependency,
    graph: InterviewGraphDependency,
    market_source: MarketSourceDependency,
) -> StartInterviewResponse:
    """Start an adaptive interview (a LangGraph thread) and return its first question."""
    review_ids: list[str] = []
    if request.review_due:
        # Server-side schedule only: the client cannot choose arbitrary ids.
        plan = build_review_plan(
            list(reversed(_load_owned(access, graph, limit=REVIEW_SESSION_LIMIT))),
            now=_now(),
        )
        review_ids = [item.question_id for item in plan.due][: request.max_questions]
        if not review_ids:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "No questions are due for review."
            )
    session_id = secrets.token_urlsafe(16)
    # Bind first: a storage failure cannot leave an unowned graph containing
    # candidate data. Failed graph starts may leave a harmless reserved id.
    with access.operation():
        access.bind(session_id)
        try:
            step = graph.start(
                session_id=session_id,
                starting_level=request.starting_level.value,
                cv_skills=request.cv_skills,
                focus_categories=request.focus_categories,
                max_questions=request.max_questions,
                review_question_ids=review_ids,
            )
        except InterviewSessionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, f"Invalid interview settings: {exc}") from exc
    assert step.next_question is not None
    return StartInterviewResponse(
        session_id=session_id,
        progress=_progress(step.session),
        question=_live_question_view(
            graph, step.session, step.next_question, market_source
        ),
    )


@router.post(
    "/sessions/{session_id}/answers",
    response_model=SubmitAnswerResponse,
)
def submit_answer(
    session_id: str,
    request: SubmitAnswerRequest,
    access: InterviewAccessDependency,
    graph: InterviewGraphDependency,
    market_source: MarketSourceDependency,
) -> SubmitAnswerResponse:
    """Resume an authorized interview and return the next question."""
    with access.operation():
        access.require(session_id)
        try:
            step = graph.answer(session_id, request.answer)
        except InterviewNotFoundError as exc:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Interview session not found."
            ) from exc
        except InterviewSessionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    assert step.evaluation is not None
    return SubmitAnswerResponse(
        evaluation=_evaluation_view(step.evaluation),
        level_before=step.level_before or str(step.session.current_level),
        level_after=step.level_after or str(step.session.current_level),
        progress=_progress(step.session),
        next_question=(
            _live_question_view(graph, step.session, step.next_question, market_source)
            if step.next_question
            else None
        ),
    )


@router.get(
    "/sessions",
    response_model=InterviewHistoryResponse,
)
def list_interviews(
    access: InterviewAccessDependency,
    graph: InterviewGraphDependency,
) -> InterviewHistoryResponse:
    """The signed-in owner's interviews, newest first (Faz 4 history)."""
    owned = _load_owned(access, graph)
    return InterviewHistoryResponse(
        interviews=[
            InterviewHistoryItem(
                session_id=s.session_id,
                started_at=s.started_at,
                finished=s.finished,
                answered=s.answered,
                max_questions=s.max_questions,
                final_level=s.final_level,
                average_score=s.average_score,
                category_scores=s.category_scores,
            )
            for s in map(summarize, owned)
        ]
    )


@router.get(
    "/progress",
    response_model=InterviewProgressResponse,
)
def interview_progress(
    access: InterviewAccessDependency,
    graph: InterviewGraphDependency,
) -> InterviewProgressResponse:
    """Per-category scores across the owner's interviews and the weakest areas."""
    # History is newest first; progress needs oldest first (ties included).
    progress = build_progress(list(reversed(_load_owned(access, graph))))
    return InterviewProgressResponse(
        sessions_with_answers=progress.sessions_with_answers,
        categories=[
            CategoryProgressView(
                category=c.category,
                first_score=c.first_score,
                latest_score=c.latest_score,
                change=c.change,
                trend=c.trend,  # type: ignore[arg-type]
                points=[
                    CategoryPointView(
                        session_id=p.session_id,
                        started_at=p.started_at,
                        average_score=p.average_score,
                    )
                    for p in c.points
                ],
            )
            for c in progress.categories
        ],
        weakest_categories=list(progress.weakest_categories),
    )


@router.get(
    "/reviews",
    response_model=ReviewPlanResponse,
)
def interview_reviews(
    access: InterviewAccessDependency,
    graph: InterviewGraphDependency,
) -> ReviewPlanResponse:
    """Spaced repetition: questions the owner struggled with that are due again."""
    now = _now()
    plan = build_review_plan(
        list(reversed(_load_owned(access, graph, limit=REVIEW_SESSION_LIMIT))), now=now
    )
    return ReviewPlanResponse(
        now=now,
        due=[_review_view(item) for item in plan.due],
        upcoming=[_review_view(item) for item in plan.upcoming],
        graduated=plan.graduated,
        next_due_at=plan.next_due_at,
    )


def _review_view(item: ReviewItem) -> ReviewItemView:
    return ReviewItemView(
        question_id=item.question_id,
        category=item.category,
        question=item.question,
        last_score=item.last.score,
        last_answered_at=item.last.answered_at,
        attempts=len(item.attempts),
        streak=item.streak,
        due_at=item.due_at,
    )


def _now() -> datetime:
    """Seam for tests: the review schedule depends on the current time."""
    return datetime.now(UTC)


def _load_owned(
    access, graph: InterviewGraphRunner, *, limit: int | None = None
) -> list[OwnedSession]:
    """Owner-scoped sessions, read under the same exclusive gate as every
    other graph operation so a concurrent deletion cannot be observed half-way."""
    with access.operation():
        owned = access.owned_sessions(limit=limit or HISTORY_LIMIT)
        sessions = []
        for session_id, created_at in owned:
            try:
                session = graph.session(session_id)
            except InterviewNotFoundError:
                continue  # owner row without checkpoints (e.g. failed start)
            sessions.append(
                OwnedSession(
                    session_id=session_id,
                    started_at=started_at(created_at),
                    session=session,
                )
            )
    return sessions


@router.get(
    "/sessions/{session_id}/report",
    response_model=InterviewReportResponse,
)
def interview_report(
    session_id: str,
    access: InterviewAccessDependency,
    graph: InterviewGraphDependency,
    container: ServiceContainerDependency,
    market_source: MarketSourceDependency,
) -> InterviewReportResponse:
    """Radar data, market alignment and a development plan for one interview.

    Signed-in owners also get the change against their earlier interviews.
    """
    with access.operation():
        access.require(session_id)
        try:
            session = graph.session(session_id)
        except InterviewNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview session not found.") from exc

    market = _market_demand(container, graph)
    previous = _previous_scores(access, graph, session_id) if access.principal is not None else None
    report = build_report(session, market=market, previous_scores=previous, categories=sorted(market))
    return InterviewReportResponse(
        session_id=session_id,
        market_source=market_source,  # type: ignore[arg-type]
        overall_score=report.overall_score,
        market_alignment=report.market_alignment,
        market_coverage=report.market_coverage,
        strengths=list(report.strengths),
        categories=[
            ReportCategoryView(
                category=c.category,
                average_score=c.average_score,
                answered=c.answered,
                market_weight=c.market_weight,
                previous_score=c.previous_score,
                change=c.change,
            )
            for c in report.categories
        ],
        plan=[
            PlanItemView(
                category=p.category,
                kind=p.kind,  # type: ignore[arg-type]
                priority=p.priority,
                score=p.score,
                market_weight=p.market_weight,
                previous_score=p.previous_score,
                study_keywords=list(p.study_keywords),
                market_skills=list(p.market_skills),
                follow_up_questions=list(p.follow_up_questions),
            )
            for p in report.plan
        ],
    )


def _market_demand(container, graph: InterviewGraphRunner) -> dict[str, MarketDemand]:
    """Demand per bank category: JobIntel's share of postings when available
    (the repository already applies it), otherwise the bank's priors."""
    weights: dict[str, list[float]] = defaultdict(list)
    for question in graph.service.question_repository.list_all():
        weights[str(question.category)].append(float(question.market_weight))
    snapshot = container.market_weights.snapshot()
    market = {}
    for category, values in weights.items():
        demand = snapshot.demand(category) if snapshot else None
        market[category] = MarketDemand(
            weight=sum(values) / len(values),
            top_skills=tuple(demand.top_skills) if demand else (),
        )
    return market


def _previous_scores(access, graph: InterviewGraphRunner, session_id: str) -> dict[str, float]:
    """Latest score per category from the owner's interviews before this one."""
    # Read as far back as the review schedule does, so older interviews
    # still find their predecessors.
    owned = list(reversed(_load_owned(access, graph, limit=REVIEW_SESSION_LIMIT)))  # oldest first
    position = next((i for i, o in enumerate(owned) if o.session_id == session_id), None)
    if position is None:
        # Outside the loaded window: its place in time is unknown, and the
        # loaded sessions may all be later ones. No baseline beats a wrong one.
        return {}
    progress = build_progress(owned[:position])
    return {c.category: c.latest_score for c in progress.categories}


@router.get(
    "/sessions/{session_id}",
    response_model=InterviewSummaryResponse,
)
def get_interview(
    session_id: str,
    access: InterviewAccessDependency,
    graph: InterviewGraphDependency,
    market_source: MarketSourceDependency,
) -> InterviewSummaryResponse:
    """Return only the requesting owner's interview summary."""
    with access.operation():
        access.require(session_id)
        try:
            session = graph.session(session_id)
        except InterviewNotFoundError as exc:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Interview session not found."
            ) from exc

    by_category: dict[str, list[float]] = defaultdict(list)
    for turn in session.turns:
        by_category[str(turn.question.category)].append(turn.evaluation.score)

    scores = session.scores
    pending = session.pending_question
    return InterviewSummaryResponse(
        session_id=session_id,
        progress=_progress(session),
        current_question=(
            _live_question_view(graph, session, pending, market_source)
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


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_interview(
    session_id: str,
    access: InterviewAccessDependency,
    container: ServiceContainerDependency,
) -> Response:
    """Erase only an authenticated owner's interview and checkpoint history."""
    if access.principal is None or access.ownership is None:
        # Never offer destructive operations in the unauthenticated demo.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview session not found.")
    with access.operation():
        try:
            container.interview_deletion.delete_owned(
                session_id=session_id, principal=access.principal
            )
        except InterviewAccessDenied as exc:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Interview session not found."
            ) from exc
        except InterviewDeletionError as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Interview deletion unavailable."
            ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
    if not all(
        hasattr(breakdown, f) for f in ("market", "cv_gap", "level_fit", "final_score")
    ):
        return None
    return SelectionView(
        market=breakdown.market,
        cv_gap=breakdown.cv_gap,
        level_fit=breakdown.level_fit,
        final_score=breakdown.final_score,
        market_source=market_source,  # type: ignore[arg-type]
    )


def _live_question_view(
    graph: InterviewGraphRunner,
    session: InterviewSession,
    question: Question,
    market_source: str,
) -> QuestionView:
    """The current question; a scheduled review is not explained by the
    selection formula, because it was not chosen by it."""
    if question.id in session.review_question_ids:
        return _question_view(question, review=True)
    return _question_view(
        question, selection=_selection(graph, session, question, market_source)
    )


def _question_view(
    question: Question, *, selection: SelectionView | None = None, review: bool = False
) -> QuestionView:
    return QuestionView(
        id=question.id,
        text=question.text,
        category=str(question.category),
        level=str(question.level),
        question_type=str(question.question_type),
        difficulty=question.difficulty,
        selection=selection,
        review=review,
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
