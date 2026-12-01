"""Run an interview on the LangGraph state machine, or print the graph.

Examples:
    uv run python -m src.scripts.run_interview_graph --demo --level MID
    uv run python -m src.scripts.run_interview_graph --draw     # Mermaid diagram

Same interview as src.scripts.run_interview, but every step goes through the
graph: the graph pauses at ask_candidate (interrupt) and is resumed with the
answer, exactly as the API does.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Sequence
from pathlib import Path

from src.application.graph.interview_graph import InterviewGraphRunner
from src.scripts.run_interview import (
    DEFAULT_BANK,
    _interactive_answer,
    build_service,
    demo_answer,
    summary,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Interview on the LangGraph state machine.")
    parser.add_argument("--level", default="JR", choices=["JR", "MID", "SENIOR"])
    parser.add_argument("--skills", default="", help="comma-separated CV skills")
    parser.add_argument("--focus", default="", help="comma-separated CV-gap categories")
    parser.add_argument("--questions", type=int, default=8)
    parser.add_argument("--bank", type=Path, default=DEFAULT_BANK)
    parser.add_argument("--semantic", action="store_true", help="use the Chroma index for relevance")
    parser.add_argument("--demo", action="store_true", help="answer automatically with scripted answers")
    parser.add_argument("--draw", action="store_true", help="print the graph as Mermaid and exit")
    args = parser.parse_args(argv)

    runner = InterviewGraphRunner(build_service(bank=args.bank, semantic=args.semantic))
    if args.draw:
        print(runner.graph.get_graph().draw_mermaid())
        return 0

    session_id = uuid.uuid4().hex
    step = runner.start(
        session_id=session_id,
        starting_level=args.level,
        cv_skills=[s for s in args.skills.split(",") if s.strip()],
        focus_categories=[c for c in args.focus.split(",") if c.strip()],
        max_questions=args.questions,
    )
    index = 0
    while step.next_question is not None:
        question = step.next_question
        print(f"\n[{index + 1}/{args.questions}] {question.level} · {question.category} · {question.question_type}")
        print(f"Q: {question.text}")
        if args.demo:
            answer = demo_answer(question, index)
            print(f"A: {answer[:110]}{'...' if len(answer) > 110 else ''}")
        else:
            answer = _interactive_answer(question, index)
            if answer is None:
                break
        step = runner.answer(session_id, answer)
        assert step.evaluation is not None
        print(f"   score {step.evaluation.score:.1f}/10 — {step.evaluation.feedback}")
        if step.level_before != step.level_after:
            print(f"   >>> level {step.level_before} -> {step.level_after}")
        index += 1

    print(summary(runner.session(session_id)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
