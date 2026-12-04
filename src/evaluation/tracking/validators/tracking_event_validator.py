from __future__ import annotations

from datetime import datetime
from typing import Any

from src.domain.validators.schema_validator import (
    SchemaValidator,
)
from src.evaluation.domain.errors.evaluation_validation_error import (
    EvaluationValidationError,
)
from src.evaluation.tracking.schemas.tracking_event_schema import (
    TRACKING_EVENT_SCHEMA,
)


class TrackingEventValidator:
    """
    TrackingEvent validation service (TRACKING_EVENT_SCHEMA), in the same
    shape as the other tracking validators, e.g. ExperimentTagValidator.
    """

    @staticmethod
    def validate(
        *,
        event_id: str,
        event_type: str,
        occurred_at: datetime,
        source: str,
        entity_type: str,
        entity_id: str,
        payload: dict[str, Any] | None,
        actor: str | None,
        run_id: str | None,
        experiment_id: str | None,
        correlation_id: str | None,
        trace_id: str | None,
        description: str | None,
        metadata: dict[str, str] | None,
    ) -> None:
        SchemaValidator.validate(
            values={
                "event_id": event_id,
                "event_type": event_type,
                "occurred_at": occurred_at,
                "source": source,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "payload": payload or {},
                "actor": actor,
                "run_id": run_id,
                "experiment_id": experiment_id,
                "correlation_id": correlation_id,
                "trace_id": trace_id,
                "description": description,
                "metadata": metadata or {},
            },
            schema=TRACKING_EVENT_SCHEMA,
            error_factory=EvaluationValidationError,
        )

        if metadata is not None:
            for key, value in metadata.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    raise EvaluationValidationError(
                        "metadata keys and values must be strings."
                    )
