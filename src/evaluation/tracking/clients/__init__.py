from __future__ import annotations

from src.evaluation.tracking.clients.external_artifact_tracking_client import (
    ExternalArtifactTrackingClient,
)
from src.evaluation.tracking.clients.external_client_lifecycle import (
    ExternalClientLifecycle,
)
from src.evaluation.tracking.clients.external_event_tracking_client import (
    ExternalEventTrackingClient,
)
from src.evaluation.tracking.clients.external_model_registry_client import (
    ExternalModelRegistryClient,
)
from src.evaluation.tracking.clients.external_run_tracking_client import (
    ExternalRunTrackingClient,
)
from src.evaluation.tracking.clients.external_tracking_client import (
    ExternalTrackingClient,
)
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.evaluation.tracking.clients.mlflow_tracking_client import (
        MLflowTrackingClient,
    )
    from src.evaluation.tracking.clients.wandb_tracking_client import (
        WandBTrackingClient,
    )

# The concrete clients need the optional `mlflow` / `wandb` packages. Load them
# on first access, so the abstract clients import without either installed.
_OPTIONAL = {
    "MLflowTrackingClient": "src.evaluation.tracking.clients.mlflow_tracking_client",
    "WandBTrackingClient": "src.evaluation.tracking.clients.wandb_tracking_client",
}


def __getattr__(name: str) -> Any:
    if name in _OPTIONAL:
        from importlib import import_module

        return getattr(import_module(_OPTIONAL[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "ExternalArtifactTrackingClient",
    "ExternalClientLifecycle",
    "ExternalEventTrackingClient",
    "ExternalModelRegistryClient",
    "ExternalRunTrackingClient",
    "ExternalTrackingClient",
    "MLflowTrackingClient",
    "WandBTrackingClient",
]