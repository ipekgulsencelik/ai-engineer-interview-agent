"""Experimental Linux subprocess adapter for CV text extraction.

The subprocess is not a security sandbox: it inherits service-user filesystem
and network privileges. Production CV endpoints remain deny-by-default.
"""

from __future__ import annotations

import json
import math
import os
import selectors
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from src.infrastructure.cv.pdfplumber_cv_text_extractor import (
    CVResourceLimitError,
    MAX_CV_TEXT_CHARS,
)
from src.infrastructure.validators.cv_file_validator import CVFileValidator

MAX_WORKER_OUTPUT_BYTES = 128 * 1024
_READ_CHUNK_BYTES = 8192
_CANCEL_POLL_SECONDS = 0.05


class IsolatedCVWorkerError(ValueError):
    """A deliberately non-sensitive worker failure."""


def _read_bounded_output(
    proc: subprocess.Popen[bytes],
    *,
    deadline: float,
    cancel_event: threading.Event | None,
) -> bytes:
    """Read at most the IPC budget; never use unbounded communicate()."""
    stdout = proc.stdout
    if stdout is None:
        raise IsolatedCVWorkerError("PDF worker output unavailable")
    os.set_blocking(stdout.fileno(), False)
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(stdout, selectors.EVENT_READ)
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise IsolatedCVWorkerError("PDF parsing was cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise IsolatedCVWorkerError("PDF parsing exceeded time limit")
            wait = (
                min(remaining, _CANCEL_POLL_SECONDS)
                if cancel_event is not None
                else remaining
            )
            if not selector.select(wait):
                continue
            # Read no more than the limit + 1 even if a compromised worker
            # floods its stdout pipe continuously.
            remaining_budget = MAX_WORKER_OUTPUT_BYTES + 1 - len(data)
            chunk = os.read(stdout.fileno(), min(_READ_CHUNK_BYTES, remaining_budget))
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) > MAX_WORKER_OUTPUT_BYTES:
                raise IsolatedCVWorkerError("PDF worker output exceeded limit")


def _wait_for_worker(
    proc: subprocess.Popen[bytes],
    *,
    deadline: float,
    cancel_event: threading.Event | None,
) -> None:
    """Honor cancellation even when the worker has closed its stdout."""
    while True:
        if cancel_event is not None and cancel_event.is_set():
            raise IsolatedCVWorkerError("PDF parsing was cancelled")
        if proc.poll() is not None:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise IsolatedCVWorkerError("PDF parsing exceeded time limit")
        wait = (
            min(remaining, _CANCEL_POLL_SECONDS)
            if cancel_event is not None
            else remaining
        )
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


def _terminate_and_reap(proc: subprocess.Popen[bytes]) -> None:
    """Kill the new process group before reaping the direct child."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            # Defensive fallback if process-group signalling did not reap it.
            proc.kill()
            proc.wait(timeout=2.0)


class IsolatedCVTextExtractor:
    """CVTextExtractor-compatible adapter with resource and IPC budgets."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 12.0,
        cancel_event: threading.Event | None = None,
    ) -> None:
        if not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= 60:
            raise ValueError("Invalid parser timeout")
        self._timeout_seconds = timeout_seconds
        self._cancel_event = cancel_event

    @staticmethod
    def _worker_command(path: Path) -> list[str]:
        return [
            sys.executable,
            "-m",
            "src.infrastructure.cv.isolated_pdf_worker",
            str(path),
        ]

    def extract_text(self, *, file_path: str | Path) -> str:
        if sys.platform != "linux":
            raise RuntimeError("Isolated PDF parser requires Linux")
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise IsolatedCVWorkerError("PDF parsing was cancelled")
        path = CVFileValidator.validate_pdf_file_path(file_path=file_path)
        deadline = time.monotonic() + self._timeout_seconds
        proc = subprocess.Popen(
            self._worker_command(path),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        try:
            output = _read_bounded_output(
                proc, deadline=deadline, cancel_event=self._cancel_event
            )
            _wait_for_worker(
                proc, deadline=deadline, cancel_event=self._cancel_event
            )
            if proc.returncode != 0:
                raise IsolatedCVWorkerError("PDF worker failed")
            try:
                result = json.loads(output)
            except (ValueError, UnicodeDecodeError) as exc:
                raise IsolatedCVWorkerError("Invalid PDF worker result") from exc
            if not isinstance(result, dict):
                raise IsolatedCVWorkerError("Invalid PDF worker result")
            match result.get("status"):
                case "limit":
                    raise CVResourceLimitError(
                        "CV exceeds supported PDF resource limits"
                    )
                case "invalid":
                    raise IsolatedCVWorkerError(
                        "Could not read text from this PDF"
                    )
                case "ok":
                    value = result.get("text")
                    if (
                        not isinstance(value, str)
                        or not value
                        or len(value) > MAX_CV_TEXT_CHARS
                    ):
                        raise IsolatedCVWorkerError("Invalid PDF worker result")
                    return value
                case _:
                    raise IsolatedCVWorkerError("Invalid PDF worker result")
        finally:
            _terminate_and_reap(proc)
