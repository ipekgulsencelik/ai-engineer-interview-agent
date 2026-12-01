"""Optional Linux process-isolated PDF adapter.

This is a defense-in-depth increment, NOT a container sandbox or permission
to enable production candidate-data endpoints. The child inherits the
service's OS permissions and filesystem visibility.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from src.infrastructure.cv.pdfplumber_cv_text_extractor import CVResourceLimitError
from src.infrastructure.validators.cv_file_validator import CVFileValidator

MAX_WORKER_OUTPUT_BYTES = 128 * 1024


class IsolatedCVWorkerError(ValueError):
    """Parser worker failed without disclosing untrusted PDF content."""


class IsolatedCVTextExtractor:
    """A process boundary with wall-clock and child resource budgets."""

    def __init__(self, *, timeout_seconds: float = 12.0) -> None:
        if timeout_seconds <= 0 or timeout_seconds > 60:
            raise ValueError("Invalid parser timeout")
        self._timeout_seconds = timeout_seconds

    def extract_text(self, *, file_path: str | Path) -> str:
        if sys.platform != "linux":
            raise RuntimeError("Isolated PDF parser requires Linux")
        path = CVFileValidator.validate_pdf_file_path(file_path=file_path)
        proc = subprocess.Popen(
            [sys.executable, "-m", "src.infrastructure.cv.isolated_pdf_worker", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        try:
            try:
                output, _ = proc.communicate(timeout=self._timeout_seconds)
            except subprocess.TimeoutExpired as exc:
                raise IsolatedCVWorkerError("PDF parsing exceeded time limit") from exc
            if proc.returncode != 0 or len(output) > MAX_WORKER_OUTPUT_BYTES:
                raise IsolatedCVWorkerError("PDF worker failed")
            try:
                result = json.loads(output)
            except (ValueError, UnicodeDecodeError) as exc:
                raise IsolatedCVWorkerError("Invalid PDF worker result") from exc
            if not isinstance(result, dict):
                raise IsolatedCVWorkerError("Invalid PDF worker result")
            match result.get("status"):
                case "limit":
                    raise CVResourceLimitError("CV exceeds supported PDF resource limits")
                case "invalid":
                    raise IsolatedCVWorkerError("Could not read text from this PDF")
                case "ok":
                    value = result.get("text")
                    if not isinstance(value, str) or not value or len(value) > 20_000:
                        raise IsolatedCVWorkerError("Invalid PDF worker result")
                    return value
                case _:
                    raise IsolatedCVWorkerError("Invalid PDF worker result")
        finally:
            # Kill the process group as well as its potential descendants.
            # No child process survives a parent-side timeout or exception.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
