"""Phase 2 evaluation data: samples to score and per-annotator human scores.

data/evaluation/phase2/
    samples.json                 50 (question, answer) samples
    annotations/<annotator>.json one file per human annotator
    llm_scores/<evaluator>.json  cached evaluator scores (run_baseline)

Every score is the rubric of DECISIONS.md decision 9 on a 0-10 scale:
technical_accuracy (40%), depth (35%), communication (25%). The overall score
is always computed from the three dimensions with those weights, for humans
and evaluators alike, so both sides are compared on the same formula.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_DIR = Path("data/evaluation/phase2")
DIMENSIONS = ("technical_accuracy", "depth", "communication")
WEIGHTS = {"technical_accuracy": 0.40, "depth": 0.35, "communication": 0.25}
ANNOTATOR_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")


class Phase2DataError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Sample:
    sample_id: str
    question_id: str
    category: str
    level: str
    question: str
    expected_points: tuple[str, ...]
    keywords: tuple[str, ...]
    answer: str
    intended_tier: str
    case_type: str


@dataclass(frozen=True, slots=True)
class RubricScore:
    technical_accuracy: float
    depth: float
    communication: float
    notes: str = ""

    def __post_init__(self) -> None:
        for name in DIMENSIONS:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 10:
                raise Phase2DataError(f"{name} must be a number from 0 to 10, got {value!r}.")

    @property
    def overall(self) -> float:
        return round(sum(WEIGHTS[d] * getattr(self, d) for d in DIMENSIONS), 2)


class Phase2Store:
    def __init__(self, directory: Path | str = DEFAULT_DIR) -> None:
        self.directory = Path(directory)

    # ------------------------------------------------------------ samples

    def load_samples(self) -> list[Sample]:
        payload = _read_json(self.directory / "samples.json")
        items = payload.get("samples") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise Phase2DataError("samples.json must contain {'samples': [...]}.")
        samples = []
        for item in items:
            try:
                samples.append(
                    Sample(
                        sample_id=item["sample_id"],
                        question_id=item["question_id"],
                        category=item["category"],
                        level=item["level"],
                        question=item["question"],
                        expected_points=tuple(item.get("expected_points", ())),
                        keywords=tuple(item.get("keywords", ())),
                        answer=item["answer"],
                        intended_tier=item.get("intended_tier", ""),
                        case_type=item.get("case_type", "standard"),
                    )
                )
            except (KeyError, TypeError) as exc:
                raise Phase2DataError(f"Invalid sample {item!r}: {exc}") from exc
        ids = [s.sample_id for s in samples]
        if len(ids) != len(set(ids)):
            raise Phase2DataError("Duplicate sample_id in samples.json.")
        return samples

    # -------------------------------------------------------- annotations

    def annotation_path(self, annotator: str) -> Path:
        if not ANNOTATOR_ID.match(annotator):
            raise Phase2DataError(
                "Annotator id must be 2-32 lowercase letters, digits, '-' or '_' "
                "(use a pseudonym such as 'rater-a', not a real name)."
            )
        return self.directory / "annotations" / f"{annotator}.json"

    def load_annotations(self, annotator: str) -> dict[str, RubricScore]:
        path = self.annotation_path(annotator)
        if not path.exists():
            return {}
        payload = _read_json(path)
        return {sid: _score_from_dict(values) for sid, values in payload.get("scores", {}).items()}

    def save_annotation(self, annotator: str, sample_id: str, score: RubricScore) -> None:
        path = self.annotation_path(annotator)
        current = self.load_annotations(annotator)
        current[sample_id] = score
        _atomic_write(
            path,
            {
                "annotator": annotator,
                "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "rubric": "decision-9 (technical 40%, depth 35%, communication 25%), 0-10",
                "scores": {sid: asdict(s) for sid, s in sorted(current.items())},
            },
        )

    def all_annotations(self) -> dict[str, dict[str, RubricScore]]:
        folder = self.directory / "annotations"
        if not folder.exists():
            return {}
        return {
            path.stem: self.load_annotations(path.stem)
            for path in sorted(folder.glob("*.json"))
            if ANNOTATOR_ID.match(path.stem)
        }

    # ------------------------------------------------------- llm scores

    def llm_scores_path(self, evaluator: str) -> Path:
        return self.directory / "llm_scores" / f"{evaluator}.json"

    def load_llm_scores(self, evaluator: str) -> dict[str, RubricScore]:
        path = self.llm_scores_path(evaluator)
        if not path.exists():
            return {}
        return {sid: _score_from_dict(v) for sid, v in _read_json(path).get("scores", {}).items()}

    def save_llm_scores(self, evaluator: str, scores: dict[str, RubricScore], meta: dict[str, Any]) -> None:
        _atomic_write(
            self.llm_scores_path(evaluator),
            {**meta, "scores": {sid: asdict(s) for sid, s in sorted(scores.items())}},
        )


def _score_from_dict(values: dict[str, Any]) -> RubricScore:
    try:
        return RubricScore(
            technical_accuracy=values["technical_accuracy"],
            depth=values["depth"],
            communication=values["communication"],
            notes=values.get("notes", ""),
        )
    except KeyError as exc:
        raise Phase2DataError(f"Missing score field {exc}.") from exc


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise Phase2DataError(f"File not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise Phase2DataError(f"{path} is not valid JSON: {exc}") from exc


def _atomic_write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
