"""Operator-triggered, bounded interview retention sweep.

Schedule from an authenticated/privileged runtime, never from user input.
"""
from __future__ import annotations

import time

from src.config.settings import settings
from src.infrastructure.containers.service_container import ServiceContainer


def main() -> None:
    if not settings.INTERVIEW_AUTH_ENABLED:
        raise SystemExit("Retention maintenance requires authenticated interview mode")
    if not 1 <= settings.INTERVIEW_RETENTION_DAYS <= 3650:
        raise SystemExit("INTERVIEW_RETENTION_DAYS must be between 1 and 3650")
    container = ServiceContainer()
    cutoff = int(time.time()) - settings.INTERVIEW_RETENTION_DAYS * 86400
    with container.interview_ownership.operation():
        result = container.interview_deletion.sweep(cutoff=cutoff, limit=100)
    print(
        f"Interview retention sweep: marked={result.marked} "
        f"erased={result.erased} failed={result.failed}"
    )
    if result.failed:
        raise SystemExit("Interview retention sweep has failed erasures; alert operator")


if __name__ == "__main__":
    main()
