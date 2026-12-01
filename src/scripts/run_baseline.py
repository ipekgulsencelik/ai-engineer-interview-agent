"""Faz 2 baseline: score the Phase 2 samples with an evaluator and compare with humans.

Usage:
    uv run python -m src.scripts.run_baseline                    # offline evaluator
    uv run python -m src.scripts.run_baseline --evaluator groq   # needs GROQ_API_KEY
    uv run python -m src.scripts.run_baseline --evaluator groq --rescore

Writes data/evaluation/phase2/llm_scores/<evaluator>.json (cache),
reports/phase2/baseline_<evaluator>.json and docs/evaluation.md.
LLM scores are cached; --rescore calls the evaluator again.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from src.domain.evaluation.evaluator import Evaluator
from src.evaluation.phase2.baseline import compute_baseline
from src.evaluation.phase2.dataset import DEFAULT_DIR, Phase2Store, RubricScore
from src.evaluation.phase2.report import render_markdown
from src.infrastructure.repositories.json_question_repository_builder import (
    JsonQuestionRepositoryBuilder,
)

DEFAULT_BANK = Path("data/question_bank/questions.json")
DEFAULT_REPORT_DIR = Path("reports/phase2")
DEFAULT_MARKDOWN = Path("docs/evaluation.md")


def build_evaluator(name: str) -> tuple[Evaluator, dict[str, str]]:
    if name == "offline":
        from src.infrastructure.evaluators.keyword_coverage_evaluator import (
            KeywordCoverageEvaluator,
        )

        return KeywordCoverageEvaluator(), {"evaluator": "offline keyword coverage"}
    if name == "groq":
        from src.application.parsers.evaluator_response_parser import EvaluatorResponseParser
        from src.application.validators.answer_validator import AnswerValidator
        from src.config.settings import settings
        from src.infrastructure.evaluators.groq_rubric_evaluator import GroqRubricEvaluator
        from src.infrastructure.llm.groq_llm_client import GroqLLMClient
        from src.infrastructure.prompting.rubric_evaluation_prompt_builder import (
            RubricEvaluationPromptBuilder,
        )

        if not settings.GROQ_API_KEY.strip():
            raise SystemExit("GROQ_API_KEY is not set (.env or environment).")
        # No fallback here: a baseline must measure the LLM, not the heuristic.
        evaluator = GroqRubricEvaluator(
            llm_client=GroqLLMClient(api_key=settings.GROQ_API_KEY, model_name=settings.GROQ_MODEL_NAME),
            prompt_builder=RubricEvaluationPromptBuilder(),
            response_parser=EvaluatorResponseParser(),
            answer_validator=AnswerValidator(),
        )
        return evaluator, {"evaluator": "groq rubric", "model": settings.GROQ_MODEL_NAME}
    raise SystemExit(f"Unknown evaluator {name!r}; use offline or groq.")


def score_samples(
    *,
    store: Phase2Store,
    evaluator_name: str,
    evaluator: Evaluator,
    meta: dict[str, str],
    bank: Path,
    rescore: bool,
    out=print,
) -> dict[str, RubricScore]:
    questions = {
        q.id: q for q in JsonQuestionRepositoryBuilder.build_default(file_path=bank).list_all()
    }
    cached = {} if rescore else store.load_llm_scores(evaluator_name)
    scores = dict(cached)
    failures = 0
    for sample in store.load_samples():
        if sample.sample_id in scores:
            continue
        question = questions.get(sample.question_id)
        if question is None:
            out(f"  skip {sample.sample_id}: question {sample.question_id} not in bank")
            continue
        try:
            result = evaluator.evaluate(question=question, answer=sample.answer)
        except Exception as exc:  # noqa: BLE001 - report and continue; rerun picks it up
            failures += 1
            out(f"  {sample.sample_id}: evaluator failed ({type(exc).__name__}); will retry next run")
            continue
        scores[sample.sample_id] = RubricScore(
            technical_accuracy=result.technical_accuracy,
            depth=result.depth,
            communication=result.communication,
        )
    store.save_llm_scores(
        evaluator_name,
        scores,
        {**meta, "scored_at": datetime.now(UTC).isoformat(timespec="seconds")},
    )
    out(f"Evaluator scored {len(scores)} samples ({len(scores) - len(cached)} new, {failures} failed).")
    return scores


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Faz 2 evaluator baseline.")
    parser.add_argument("--evaluator", default="offline", choices=["offline", "groq"])
    parser.add_argument("--data", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--bank", type=Path, default=DEFAULT_BANK)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--markdown", type=Path, default=DEFAULT_MARKDOWN)
    parser.add_argument("--rescore", action="store_true", help="ignore cached evaluator scores")
    args = parser.parse_args(argv)

    store = Phase2Store(args.data)
    evaluator, meta = build_evaluator(args.evaluator)
    scores = score_samples(
        store=store,
        evaluator_name=args.evaluator,
        evaluator=evaluator,
        meta=meta,
        bank=args.bank,
        rescore=args.rescore,
    )

    report = compute_baseline(
        samples=store.load_samples(),
        annotations=store.all_annotations(),
        evaluator_name=args.evaluator,
        evaluator_scores=scores,
    )
    args.report_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.report_dir / f"baseline_{args.evaluator}.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(render_markdown(report), encoding="utf-8")

    decision = report["decision"]
    print(f"Decision: {decision['status']} — " + "; ".join(decision["reasons"]))
    print(f"Wrote {json_path} and {args.markdown}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
