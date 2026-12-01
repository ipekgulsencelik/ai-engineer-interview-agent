"""Crash-recovery tests for partially executed durable LangGraph steps."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("langgraph.checkpoint.sqlite")

from src.application.graph.interview_graph import (  # noqa: E402
    ASK_CANDIDATE,
    EVALUATE_ANSWER,
    UPDATE_LEVEL,
)
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)
from src.domain.entities.question import Question  # noqa: E402
from src.domain.evaluation.evaluator import Evaluator  # noqa: E402
from src.domain.results.evaluation_result import EvaluationResult  # noqa: E402


def _container(path: Path) -> ServiceContainer:
    return ServiceContainer(
        use_semantic_retrieval=False,
        market_data_directory="/nonexistent-market-data",
        interview_db_path=path,
    )


class CrashOnceEvaluator(Evaluator):
    def evaluate(self, *, question: Question, answer: str) -> EvaluationResult:
        raise RuntimeError("Simulated crash during answer evaluation")


class CountEvaluator(Evaluator):
    def __init__(self, original: Evaluator) -> None:
        self.original = original
        self.calls = 0

    def evaluate(self, *, question: Question, answer: str) -> EvaluationResult:
        self.calls += 1
        return self.original.evaluate(question=question, answer=answer)


def test_get_recovers_saved_answer_without_grading_again(tmp_path: Path) -> None:
    db = tmp_path / "recover-evaluation.sqlite"
    first = _container(db)
    first.interview_session_service.evaluator = CrashOnceEvaluator()
    runner = first.interview_graph
    runner.start(session_id="crashed-evaluation", max_questions=3)
    with pytest.raises(RuntimeError, match="Simulated crash"):
        runner.answer("crashed-evaluation", "persisted original answer")
    snapshot = runner.graph.get_state(runner._config("crashed-evaluation"))
    assert EVALUATE_ANSWER in snapshot.next

    restarted = _container(db)
    original = restarted.interview_session_service.evaluator
    counter = CountEvaluator(original)
    restarted.interview_session_service.evaluator = counter
    recovered = restarted.interview_graph
    session = recovered.session("crashed-evaluation")
    assert len(session.turns) == 1
    assert session.turns[0].answer == "persisted original answer"
    assert session.pending_question is not None
    assert ASK_CANDIDATE in recovered.graph.get_state(
        recovered._config("crashed-evaluation")
    ).next
    assert counter.calls == 1
    # Repeated browser refresh must read the checkpoint, not grade again.
    assert len(recovered.session("crashed-evaluation").turns) == 1
    assert counter.calls == 1


def test_retry_after_crash_recovers_existing_answer_instead_of_new_payload(
    tmp_path: Path,
) -> None:
    db = tmp_path / "recover-retry.sqlite"
    first = _container(db)
    first.interview_session_service.evaluator = CrashOnceEvaluator()
    first.interview_graph.start(session_id="retry", max_questions=3)
    with pytest.raises(RuntimeError, match="Simulated crash"):
        first.interview_graph.answer("retry", "saved answer")

    resumed = _container(db)
    outcome = resumed.interview_graph.answer("retry", "resent answer differs")
    assert outcome.evaluation is not None
    assert len(outcome.session.turns) == 1
    assert outcome.session.turns[0].answer == "saved answer"
    assert outcome.next_question is not None


def test_recovery_of_checkpoint_after_scoring_before_recording(
    tmp_path: Path,
) -> None:
    db = tmp_path / "recover-record.sqlite"
    first = _container(db)
    service = first.interview_session_service
    def crash_before_record(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Simulated crash during record")

    service.record_answer = crash_before_record  # type: ignore[method-assign]
    first.interview_graph.start(session_id="record", max_questions=3)
    with pytest.raises(RuntimeError, match="Simulated crash"):
        first.interview_graph.answer("record", "original response")
    snapshot = first.interview_graph.graph.get_state(
        first.interview_graph._config("record")
    )
    assert UPDATE_LEVEL in snapshot.next

    restarted = _container(db)
    counter = CountEvaluator(restarted.interview_session_service.evaluator)
    restarted.interview_session_service.evaluator = counter
    session = restarted.interview_graph.session("record")
    assert len(session.turns) == 1
    assert session.turns[0].answer == "original response"
    # Evaluation was already checkpointed, so only record_answer runs again.
    assert counter.calls == 0
    assert len(restarted.interview_graph.session("record").turns) == 1
    assert counter.calls == 0
