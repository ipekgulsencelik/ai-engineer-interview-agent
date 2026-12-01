"""The LangGraph interview: real nodes, interrupt/resume, checkpointed state."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.application.graph.interview_graph import (
    ASK_CANDIDATE,
    InterviewGraphRunner,
    InterviewNotFoundError,
)
from src.application.graph.session_codec import session_from_dict, session_to_dict
from src.application.services.interview_session_service import (
    InterviewSessionError,
    InterviewSessionService,
)
from src.domain.entities.question import Question
from src.domain.evaluation.evaluator import Evaluator
from src.domain.metadata.evaluation_metadata import EvaluationMetadata
from src.domain.results.evaluation_result import EvaluationResult
from src.domain.scoring.question_priority_scorer import QuestionPriorityScorer
from src.infrastructure.repositories.json_question_repository_builder import (
    JsonQuestionRepositoryBuilder,
)

BANK = Path(__file__).resolve().parents[3] / "data/question_bank/questions.json"


class CountingEvaluator(Evaluator):
    def __init__(self, scores: list[float]) -> None:
        self.scores = list(scores)
        self.calls = 0

    def evaluate(self, *, question: Question, answer: str) -> EvaluationResult:
        self.calls += 1
        score = self.scores.pop(0)
        return EvaluationResult(
            score=score,
            feedback=f"graded {question.id}",
            technical_accuracy=score,
            depth=score,
            communication=score,
            metadata=EvaluationMetadata(
                confidence=0.9,
                rubric_version="test",
                missing_keywords=("x",),
                follow_up_question="why?",
            ),
        )


def runner(scores: list[float]) -> tuple[InterviewGraphRunner, CountingEvaluator]:
    evaluator = CountingEvaluator(scores)
    service = InterviewSessionService(
        question_repository=JsonQuestionRepositoryBuilder.build_default(file_path=BANK),
        scoring_engine=QuestionPriorityScorer(),
        evaluator=evaluator,
    )
    return InterviewGraphRunner(service), evaluator


def test_start_pauses_at_the_first_question() -> None:
    graph, evaluator = runner([])

    step = graph.start(session_id="s1", starting_level="MID", max_questions=3)

    assert step.next_question is not None and step.next_question.level == "MID"
    assert step.session.pending_question == step.next_question
    assert graph.graph.get_state({"configurable": {"thread_id": "s1"}}).next == (ASK_CANDIDATE,)
    assert evaluator.calls == 0


def test_full_interview_promotes_and_ends() -> None:
    graph, evaluator = runner([9, 9, 9, 6])
    graph.start(session_id="s1", starting_level="MID", max_questions=4)

    steps = [graph.answer("s1", f"answer {i}") for i in range(4)]

    assert [s.level_after for s in steps] == ["MID", "MID", "SENIOR", "SENIOR"]
    assert steps[2].next_question is not None and steps[2].next_question.level == "SENIOR"
    assert steps[-1].next_question is None and steps[-1].session.is_finished
    assert evaluator.calls == 4  # resuming never re-grades an answer
    with pytest.raises(InterviewSessionError, match="finished"):
        graph.answer("s1", "one more")


def test_evaluation_survives_the_checkpoint_round_trip() -> None:
    graph, _ = runner([7])
    graph.start(session_id="s1", max_questions=2)

    step = graph.answer("s1", "my answer")

    assert step.evaluation is not None
    assert step.evaluation.metadata.missing_keywords == ("x",)  # tuple, not list
    turn = graph.session("s1").turns[0]
    assert turn.answer == "my answer" and turn.evaluation == step.evaluation


def test_interviews_are_isolated_by_thread() -> None:
    graph, _ = runner([9, 2])
    graph.start(session_id="a", starting_level="JR", max_questions=3)
    graph.start(session_id="b", starting_level="SENIOR", max_questions=3)

    graph.answer("a", "x")
    graph.answer("b", "y")

    assert graph.session("a").turns[0].evaluation.score == 9
    assert graph.session("b").turns[0].evaluation.score == 2
    assert graph.session("b").turns[0].question.level == "SENIOR"


def test_empty_answer_is_rejected_without_consuming_the_question() -> None:
    graph, evaluator = runner([6])
    first = graph.start(session_id="s1", max_questions=2)

    with pytest.raises(InterviewSessionError):
        graph.answer("s1", "   ")

    assert evaluator.calls == 0
    assert graph.session("s1").pending_question == first.next_question


def test_unknown_interview() -> None:
    graph, _ = runner([])
    with pytest.raises(InterviewNotFoundError):
        graph.session("missing")


def test_old_threads_are_evicted() -> None:
    evaluator = CountingEvaluator([])
    service = InterviewSessionService(
        question_repository=JsonQuestionRepositoryBuilder.build_default(file_path=BANK),
        scoring_engine=QuestionPriorityScorer(),
        evaluator=evaluator,
    )
    graph = InterviewGraphRunner(service, max_threads=2)
    for sid in ("a", "b", "c"):
        graph.start(session_id=sid, max_questions=2)

    with pytest.raises(InterviewNotFoundError):
        graph.session("a")
    assert graph.session("c").pending_question is not None


def test_session_codec_round_trip() -> None:
    graph, _ = runner([8, 3])
    graph.start(session_id="s1", starting_level="MID", focus_categories=["evaluation"], max_questions=3)
    graph.answer("s1", "first")
    graph.answer("s1", "second")
    session = graph.session("s1")

    assert session_from_dict(session_to_dict(session)) == session


def test_graph_shape() -> None:
    graph, _ = runner([])
    drawn = graph.graph.get_graph()

    assert set(drawn.nodes) >= {"select_question", "ask_candidate", "evaluate_answer", "update_level"}
    edges = {(e.source, e.target) for e in drawn.edges}
    assert ("select_question", "ask_candidate") in edges
    assert ("ask_candidate", "evaluate_answer") in edges
    assert ("evaluate_answer", "update_level") in edges
    assert ("update_level", "select_question") in edges
    assert ("update_level", "__end__") in edges
