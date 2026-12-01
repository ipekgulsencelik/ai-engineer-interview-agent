"""Linux worker smoke and fault-injection tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from src.infrastructure.cv.isolated_cv_text_extractor import (
    IsolatedCVTextExtractor,
    IsolatedCVWorkerError,
)
from tests.helpers.pdf_factory import text_pdf

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux worker only")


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
    with pytest.raises(ValueError):
        IsolatedCVTextExtractor(timeout_seconds=0)
    with pytest.raises(ValueError):
        IsolatedCVTextExtractor(timeout_seconds=61)
