"""Linux isolated worker: real-PDF smoke and bounded IPC fault injection."""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

from src.infrastructure.cv.isolated_cv_text_extractor import (
    IsolatedCVTextExtractor,
    IsolatedCVWorkerError,
    MAX_WORKER_OUTPUT_BYTES,
)
from tests.helpers.pdf_factory import text_pdf

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux worker only")


def _fake_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    *,
    timeout_seconds: float = 2.0,
    cancel_event: threading.Event | None = None,
) -> tuple[IsolatedCVTextExtractor, Path]:
    path = tmp_path / "synthetic.pdf"
    path.write_bytes(b"%PDF-synthetic")
    extractor = IsolatedCVTextExtractor(
        timeout_seconds=timeout_seconds,
        cancel_event=cancel_event,
    )
    monkeypatch.setattr(
        extractor,
        "_worker_command",
        lambda _: [sys.executable, "-c", source],
    )
    return extractor, path


def _assert_reaped(pid_path: Path) -> None:
    pid = int(pid_path.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_extracts_real_pdf_in_separate_process(tmp_path: Path) -> None:
    path = tmp_path / "cv.pdf"
    path.write_bytes(text_pdf(["Python RAG"], pages=1))
    assert "Python RAG" in IsolatedCVTextExtractor().extract_text(file_path=path)


def test_rejects_invalid_pdf_without_leaking_parser_errors(tmp_path: Path) -> None:
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"%PDF-not-valid")
    with pytest.raises(IsolatedCVWorkerError, match="Could not read"):
        IsolatedCVTextExtractor().extract_text(file_path=path)


def test_rejects_excessive_pages(tmp_path: Path) -> None:
    path = tmp_path / "large.pdf"
    path.write_bytes(text_pdf(["private"], pages=11))
    with pytest.raises(ValueError, match="resource limits"):
        IsolatedCVTextExtractor().extract_text(file_path=path)


def test_timeout_configuration_is_bounded() -> None:
    for bad_value in (0, 61, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="Invalid parser timeout"):
            IsolatedCVTextExtractor(timeout_seconds=bad_value)


def test_worker_stdout_over_budget_is_rejected_before_buffer_growth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = (
        "import sys; "
        f"sys.stdout.buffer.write(b'A' * {MAX_WORKER_OUTPUT_BYTES + 1000}); "
        "sys.stdout.flush()"
    )
    extractor, path = _fake_worker(tmp_path, monkeypatch, source)
    with pytest.raises(IsolatedCVWorkerError, match="output exceeded limit"):
        extractor.extract_text(file_path=path)


@pytest.mark.parametrize(
    "source",
    [
        "print('not a json message')",
        "print('[]')",
        "print('{\"status\": \"unexpected\"}')",
        "print('{\"status\": \"ok\", \"text\": 9}')",
    ],
)
def test_malformed_worker_messages_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    extractor, path = _fake_worker(tmp_path, monkeypatch, source)
    with pytest.raises(IsolatedCVWorkerError, match="Invalid PDF worker result"):
        extractor.extract_text(file_path=path)


def test_timeout_terminates_and_reaps_blocked_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_path = tmp_path / "timed-out.pid"
    source = (
        "import os,time,pathlib; "
        f"pathlib.Path({str(pid_path)!r}).write_text(str(os.getpid())); "
        "time.sleep(30)"
    )
    extractor, path = _fake_worker(
        tmp_path, monkeypatch, source, timeout_seconds=0.6
    )
    with pytest.raises(IsolatedCVWorkerError, match="exceeded time limit"):
        extractor.extract_text(file_path=path)
    assert pid_path.exists()
    _assert_reaped(pid_path)


def test_cancellation_event_terminates_running_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_path = tmp_path / "cancelled.pid"
    source = (
        "import os,time,pathlib; "
        f"pathlib.Path({str(pid_path)!r}).write_text(str(os.getpid())); "
        "time.sleep(30)"
    )
    cancelled = threading.Event()
    extractor, path = _fake_worker(
        tmp_path, monkeypatch, source, cancel_event=cancelled
    )

    def request_cancellation() -> None:
        deadline = time.monotonic() + 3.0
        while not pid_path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        cancelled.set()

    trigger = threading.Thread(target=request_cancellation, daemon=True)
    trigger.start()
    try:
        with pytest.raises(IsolatedCVWorkerError, match="was cancelled"):
            extractor.extract_text(file_path=path)
    finally:
        trigger.join(timeout=3)
    assert pid_path.exists()
    _assert_reaped(pid_path)


def test_cancelled_before_spawn_never_starts_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancelled = threading.Event()
    cancelled.set()
    extractor, path = _fake_worker(
        tmp_path, monkeypatch, "raise RuntimeError('must not execute')",
        cancel_event=cancelled,
    )
    with pytest.raises(IsolatedCVWorkerError, match="was cancelled"):
        extractor.extract_text(file_path=path)


def test_cancellation_after_stdout_eof_interrupts_worker_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed_path = tmp_path / "stdout-closed"
    source = (
        "import os,sys,time,pathlib; "
        "sys.stdout.write(__import__('json').dumps(dict(status='ok', text='hello'))); "
        "sys.stdout.flush(); "
        "os.close(1); "
        f"pathlib.Path({str(closed_path)!r}).write_text('closed'); "
        "time.sleep(30)"
    )
    cancelled = threading.Event()
    extractor, path = _fake_worker(
        tmp_path, monkeypatch, source, cancel_event=cancelled
    )

    def request_cancellation() -> None:
        deadline = time.monotonic() + 3.0
        while not closed_path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        cancelled.set()

    trigger = threading.Thread(target=request_cancellation, daemon=True)
    trigger.start()
    try:
        with pytest.raises(IsolatedCVWorkerError, match="was cancelled"):
            extractor.extract_text(file_path=path)
    finally:
        trigger.join(timeout=3)
    assert closed_path.exists()


def test_worker_protocol_preserves_supplementary_unicode_in_utf8(
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    import json

    from src.infrastructure.cv.isolated_pdf_worker import _write_reply

    value = "\\U00020000" * 12_000
    _write_reply({"status": "ok", "text": value})
    payload = capsysbinary.readouterr().out
    assert len(payload) <= MAX_WORKER_OUTPUT_BYTES
    assert json.loads(payload)["text"] == value


def test_parent_accepts_bounded_supplementary_unicode_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = "\\U00020000" * 12_000
    source = (
        "import json,sys; "
        "sys.stdout.buffer.write(json.dumps("
        "{'status':'ok','text':'\\\\U00020000' * 12000}, "
        "ensure_ascii=False).encode('utf-8'))"
    )
    extractor, path = _fake_worker(tmp_path, monkeypatch, source)
    assert extractor.extract_text(file_path=path) == value


def test_real_pdf_with_non_ascii_text_works_in_isolated_parser(
    tmp_path: Path,
) -> None:
    path = tmp_path / "unicode-cv.pdf"
    path.write_bytes(text_pdf(["Résumé café naïve"]))
    result = IsolatedCVTextExtractor().extract_text(file_path=path)
    assert "Résumé" in result
    assert "café" in result
