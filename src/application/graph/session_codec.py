"""Explicit JSON codec for interview sessions in LangGraph state.

LangGraph's default checkpoint serializer does not round-trip these frozen,
slotted domain dataclasses: tuples come back as lists and nested evaluation
results come back as None, silently. Graph state therefore holds plain JSON
data produced here, which also makes checkpoints portable to a durable
checkpointer (SQLite/Postgres) later.
"""

from __future__ import annotations

from typing import Any

from src.application.services.interview_session_service import (
    InterviewSession,
    InterviewTurn,
)
from src.domain.entities.question import Question
from src.domain.enums.level import Level
from src.domain.enums.question_category import QuestionCategory
from src.domain.enums.question_type import QuestionType
from src.domain.metadata.evaluation_metadata import EvaluationMetadata
from src.domain.results.evaluation_result import EvaluationResult

SessionData = dict[str, Any]
CODEC_VERSION = 1


def question_to_dict(q: Question) -> dict[str, Any]:
    return {
        "id": q.id,
        "text": q.text,
        "category": str(q.category),
        "level": str(q.level),
        "difficulty": q.difficulty,
        "question_type": str(q.question_type),
        "expected_points": list(q.expected_points),
        "keywords": list(q.keywords),
        "followup": q.followup,
        "ideal_answer_hint": q.ideal_answer_hint,
        "market_weight": q.market_weight,
        "followup_allowed": q.followup_allowed,
    }


def question_from_dict(d: dict[str, Any]) -> Question:
    return Question(
        id=d["id"],
        text=d["text"],
        category=QuestionCategory(d["category"]),
        level=Level(d["level"]),
        difficulty=d["difficulty"],
        question_type=QuestionType(d["question_type"]),
        expected_points=list(d["expected_points"]),
        keywords=list(d["keywords"]),
        followup=d["followup"],
        ideal_answer_hint=d["ideal_answer_hint"],
        market_weight=d["market_weight"],
        followup_allowed=d["followup_allowed"],
    )


def evaluation_to_dict(e: EvaluationResult) -> dict[str, Any]:
    m = e.metadata
    return {
        "score": e.score,
        "feedback": e.feedback,
        "technical_accuracy": e.technical_accuracy,
        "depth": e.depth,
        "communication": e.communication,
        "metadata": {
            "confidence": m.confidence,
            "rubric_version": m.rubric_version,
            "latency_seconds": m.latency_seconds,
            "total_tokens": m.total_tokens,
            "missing_keywords": list(m.missing_keywords),
            "follow_up_question": m.follow_up_question,
        },
    }


def evaluation_from_dict(d: dict[str, Any]) -> EvaluationResult:
    m = d["metadata"]
    return EvaluationResult(
        score=d["score"],
        feedback=d["feedback"],
        technical_accuracy=d["technical_accuracy"],
        depth=d["depth"],
        communication=d["communication"],
        metadata=EvaluationMetadata(
            confidence=m["confidence"],
            rubric_version=m["rubric_version"],
            latency_seconds=m["latency_seconds"],
            total_tokens=m["total_tokens"],
            missing_keywords=tuple(m["missing_keywords"]),
            follow_up_question=m["follow_up_question"],
        ),
    )


def turn_to_dict(t: InterviewTurn) -> dict[str, Any]:
    return {
        "question": question_to_dict(t.question),
        "answer": t.answer,
        "evaluation": evaluation_to_dict(t.evaluation),
        "level_before": str(t.level_before),
        "level_after": str(t.level_after),
    }


def turn_from_dict(d: dict[str, Any]) -> InterviewTurn:
    return InterviewTurn(
        question=question_from_dict(d["question"]),
        answer=d["answer"],
        evaluation=evaluation_from_dict(d["evaluation"]),
        level_before=Level(d["level_before"]),
        level_after=Level(d["level_after"]),
    )


def session_to_dict(s: InterviewSession) -> SessionData:
    return {
        "codec_version": CODEC_VERSION,
        "current_level": str(s.current_level),
        "cv_skills": list(s.cv_skills),
        "focus_categories": list(s.focus_categories),
        "max_questions": s.max_questions,
        "turns": [turn_to_dict(t) for t in s.turns],
        "scores_at_level": list(s.scores_at_level),
        "pending_question": question_to_dict(s.pending_question) if s.pending_question else None,
        "review_question_ids": list(s.review_question_ids),
    }


def session_from_dict(d: SessionData) -> InterviewSession:
    if d.get("codec_version") != CODEC_VERSION:
        raise ValueError(f"Unsupported session codec version: {d.get('codec_version')!r}")
    return InterviewSession(
        current_level=Level(d["current_level"]),
        cv_skills=tuple(d["cv_skills"]),
        focus_categories=tuple(d["focus_categories"]),
        max_questions=d["max_questions"],
        turns=tuple(turn_from_dict(t) for t in d["turns"]),
        scores_at_level=tuple(d["scores_at_level"]),
        pending_question=question_from_dict(d["pending_question"]) if d["pending_question"] else None,
        # Optional: checkpoints written before spaced repetition have no reviews.
        review_question_ids=tuple(d.get("review_question_ids", ())),
    )
