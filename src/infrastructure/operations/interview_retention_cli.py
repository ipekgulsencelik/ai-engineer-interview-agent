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
        removed = container.interview_deletion.sweep(cutoff=cutoff, limit=100)
    print(f"Interview retention sweep: {removed} checkpoint threads erased")


if __name__ == "__main__":
    main()
