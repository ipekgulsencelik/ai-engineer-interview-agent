"""The adaptive interview as a LangGraph state machine.

    START -> select_question -> ask_candidate -> evaluate_answer -> update_level
                    ^             (interrupt)                            |
                    +--------------- not finished -----------------------+
                                                       finished -> END

- Each node is one step of InterviewSessionService, so the graph is the
  orchestration and the service holds the rules.
- ask_candidate pauses the graph with `interrupt`; the API resumes it with the
  candidate's answer (`Command(resume=...)`). The thread id is the interview
  session id, and the checkpointer keeps the state between requests.
- Grading is its own node: on resume LangGraph re-runs the interrupted node,
  so keeping the (paid) LLM call out of it avoids grading an answer twice.
- State holds JSON produced by session_codec, never domain objects (see that
  module for why).
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from src.application.graph.session_codec import (
    SessionData,
    evaluation_from_dict,
    evaluation_to_dict,
    question_from_dict,
    question_to_dict,
    session_from_dict,
    session_to_dict,
)
from src.application.services.interview_session_service import (
    InterviewSession,
    InterviewSessionError,
    InterviewSessionService,
)
from src.domain.entities.question import Question
from src.domain.results.evaluation_result import EvaluationResult

SELECT_QUESTION = "select_question"
ASK_CANDIDATE = "ask_candidate"
EVALUATE_ANSWER = "evaluate_answer"
UPDATE_LEVEL = "update_level"
DEFAULT_MAX_THREADS = 1000


class InterviewGraphState(TypedDict, total=False):
    session: SessionData
    question: dict[str, Any] | None
    answer: str | None
    evaluation: dict[str, Any] | None
    level_before: str | None
    level_after: str | None


class InterviewNotFoundError(KeyError):
    pass


@dataclass(frozen=True, slots=True)
class InterviewStep:
    """What the caller needs after starting or answering."""

    session: InterviewSession
    next_question: Question | None
    evaluation: EvaluationResult | None = None
    level_before: str | None = None
    level_after: str | None = None


def build_interview_graph(
    service: InterviewSessionService,
    *,
    checkpointer: BaseCheckpointSaver | None = None,
):
    def select_question(state: InterviewGraphState) -> InterviewGraphState:
        session, question = service.next_question(session_from_dict(state["session"]))
        return {
            "session": session_to_dict(session),
            "question": question_to_dict(question),
            "answer": None,
        }

    def ask_candidate(state: InterviewGraphState) -> InterviewGraphState:
        answer = interrupt({"question": state["question"]})
        return {"answer": answer}

    def evaluate_answer(state: InterviewGraphState) -> InterviewGraphState:
        evaluation = service.evaluate_answer(
            session_from_dict(state["session"]),
            answer=state["answer"] or "",
        )
        return {"evaluation": evaluation_to_dict(evaluation)}

    def update_level(state: InterviewGraphState) -> InterviewGraphState:
        assert state.get("evaluation") is not None
        outcome = service.record_answer(
            session_from_dict(state["session"]),
            answer=state["answer"] or "",
            evaluation=evaluation_from_dict(state["evaluation"]),  # type: ignore[arg-type]
        )
        return {
            "session": session_to_dict(outcome.session),
            "question": None,
            "level_before": str(outcome.turn.level_before),
            "level_after": str(outcome.turn.level_after),
        }

    def after_update(state: InterviewGraphState) -> Literal["select_question", "__end__"]:
        finished = session_from_dict(state["session"]).is_finished
        return END if finished else SELECT_QUESTION

    graph = StateGraph(InterviewGraphState)
    graph.add_node(SELECT_QUESTION, select_question)
    graph.add_node(ASK_CANDIDATE, ask_candidate)
    graph.add_node(EVALUATE_ANSWER, evaluate_answer)
    graph.add_node(UPDATE_LEVEL, update_level)
    graph.add_edge(START, SELECT_QUESTION)
    graph.add_edge(SELECT_QUESTION, ASK_CANDIDATE)
    graph.add_edge(ASK_CANDIDATE, EVALUATE_ANSWER)
    graph.add_edge(EVALUATE_ANSWER, UPDATE_LEVEL)
    graph.add_conditional_edges(UPDATE_LEVEL, after_update, [SELECT_QUESTION, END])
    return graph.compile(checkpointer=checkpointer or InMemorySaver())


class InterviewGraphRunner:
    """
    Runs interviews on the graph, one LangGraph thread per interview.

    With the in-memory checkpointer interviews live in this process, bounded
    to max_threads (oldest evicted). With a durable checkpointer (SQLite)
    they survive restarts and are never evicted here: this process only knows
    the interviews it started, not those created before a restart.
    """

    def __init__(
        self,
        service: InterviewSessionService,
        *,
        checkpointer: BaseCheckpointSaver | None = None,
        max_threads: int | None = DEFAULT_MAX_THREADS,
    ) -> None:
        self.service = service
        self._checkpointer = checkpointer or InMemorySaver()
        self._graph = build_interview_graph(service, checkpointer=self._checkpointer)
        in_memory = isinstance(self._checkpointer, InMemorySaver)
        self._max_threads = max_threads if in_memory else None
        self._threads: OrderedDict[str, None] = OrderedDict()
        self._lock = threading.Lock()
        # Bound memory even for durable stores while serializing operations on
        # the same session within this API worker. Cross-worker leases are a
        # separate deployment requirement.
        self._session_locks = tuple(threading.RLock() for _ in range(64))

    @property
    def graph(self):
        return self._graph

    def start(
        self,
        *,
        session_id: str,
        starting_level: str = "JR",
        cv_skills: tuple[str, ...] | list[str] = (),
        focus_categories: tuple[str, ...] | list[str] = (),
        max_questions: int = 15,
        review_question_ids: tuple[str, ...] | list[str] = (),
    ) -> InterviewStep:
        with self._session_lock(session_id):
            session = self.service.start_session(
                starting_level=starting_level,
                cv_skills=cv_skills,
                focus_categories=focus_categories,
                max_questions=max_questions,
                review_question_ids=review_question_ids,
            )
            self._remember(session_id)
            self._graph.invoke(
                {"session": session_to_dict(session)}, self._config(session_id)
            )
            return self._step(session_id)

    def answer(self, session_id: str, answer: str) -> InterviewStep:
        if not answer.strip():
            raise InterviewSessionError("Answer cannot be empty.")
        with self._session_lock(session_id):
            snapshot = self._snapshot(session_id)
            if ASK_CANDIDATE not in snapshot.next:
                if self._recover_inflight(session_id, snapshot.next):
                    # An answer is already checkpointed for this turn. Resume
                    # that work rather than grading the retry payload again.
                    self._touch(session_id)
                    return self._step(session_id, with_result=True)
                raise InterviewSessionError("Interview is finished.")
            self._graph.invoke(Command(resume=answer), self._config(session_id))
            self._touch(session_id)
            return self._step(session_id, with_result=True)

    def delete(self, session_id: str) -> None:
        """Remove one thread via the checkpointer's supported deletion API."""
        with self._session_lock(session_id):
            self._checkpointer.delete_thread(session_id)
            with self._lock:
                self._threads.pop(session_id, None)

    def session(self, session_id: str) -> InterviewSession:
        with self._session_lock(session_id):
            snapshot = self._snapshot(session_id)
            if self._recover_inflight(session_id, snapshot.next):
                snapshot = self._snapshot(session_id)
            return session_from_dict(snapshot.values["session"])

    def _recover_inflight(
        self, session_id: str, next_nodes: tuple[str, ...]
    ) -> bool:
        """Finish an already-accepted answer after a restart or failed call.

        The checkpoint owns the answer; no new input is submitted. An
        evaluator may still be called again if the process died before its
        result was durably checkpointed. External exactly-once LLM billing
        requires a separate idempotency ledger.
        """
        if not next_nodes or ASK_CANDIDATE in next_nodes:
            return False
        recoverable = {EVALUATE_ANSWER, UPDATE_LEVEL, SELECT_QUESTION}
        if not set(next_nodes).issubset(recoverable):
            raise InterviewSessionError("Unsupported interview recovery state.")
        self._graph.invoke(None, self._config(session_id))
        return True

    def _session_lock(self, session_id: str) -> threading.RLock:
        return self._session_locks[hash(session_id) % len(self._session_locks)]

    # ------------------------------------------------------------------

    @staticmethod
    def _config(session_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": session_id}}

    def _snapshot(self, session_id: str):
        snapshot = self._graph.get_state(self._config(session_id))
        if not snapshot.values:
            raise InterviewNotFoundError(session_id)
        return snapshot

    def _step(self, session_id: str, *, with_result: bool = False) -> InterviewStep:
        values = self._snapshot(session_id).values
        session = session_from_dict(values["session"])
        question = values.get("question")
        evaluation = values.get("evaluation") if with_result else None
        return InterviewStep(
            session=session,
            next_question=question_from_dict(question) if question else None,
            evaluation=evaluation_from_dict(evaluation) if evaluation else None,
            level_before=values.get("level_before") if with_result else None,
            level_after=values.get("level_after") if with_result else None,
        )

    def _remember(self, session_id: str) -> None:
        if self._max_threads is None:
            return
        with self._lock:
            self._threads[session_id] = None
            while len(self._threads) > self._max_threads:
                oldest, _ = self._threads.popitem(last=False)
                self._checkpointer.delete_thread(oldest)

    def _touch(self, session_id: str) -> None:
        with self._lock:
            if session_id in self._threads:
                self._threads.move_to_end(session_id)
