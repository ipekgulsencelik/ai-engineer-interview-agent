"""Resource budgets prevent oversized PDF text reaching LLM extraction."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.infrastructure.cv import pdfplumber_cv_text_extractor as cv
from src.infrastructure.cv.pdfplumber_cv_text_extractor import (
    CVResourceLimitError,
    PdfPlumberCVTextExtractor,
)
from tests.helpers.pdf_factory import text_pdf


def test_accepts_cv_at_page_limit(tmp_path: Path) -> None:
    path = tmp_path / "ten.pdf"
    path.write_bytes(text_pdf(["Python RAG"], pages=cv.MAX_CV_PAGES))
    result = PdfPlumberCVTextExtractor().extract_text(file_path=path)
    assert result.count("Python RAG") == cv.MAX_CV_PAGES


def test_rejects_page_over_limit_instead_of_silently_truncating(
    tmp_path: Path,
) -> None:
    path = tmp_path / "eleven.pdf"
    path.write_bytes(text_pdf(["Private CV data"], pages=cv.MAX_CV_PAGES + 1))
    with pytest.raises(CVResourceLimitError, match="too many PDF pages"):
        PdfPlumberCVTextExtractor().extract_text(file_path=path)


def test_rejects_oversized_extracted_text_before_next_page_or_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "synthetic.pdf"
    path.write_bytes(b"%PDF-test")
    page = SimpleNamespace(
        width=612, height=792, chars=[],
        extract_text=lambda: "P" * (cv.MAX_CV_TEXT_CHARS + 1),
    )

    class FakePDF:
        pages = [page]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(cv.pdfplumber, "open", lambda _: FakePDF())
    with pytest.raises(CVResourceLimitError, match="text exceeds"):
        PdfPlumberCVTextExtractor().extract_text(file_path=path)


def test_combined_text_limit_includes_page_separators(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "synthetic.pdf"
    path.write_bytes(b"%PDF-test")
    first = SimpleNamespace(
        width=612, height=792, chars=[],
        extract_text=lambda: "x" * (cv.MAX_CV_TEXT_CHARS - 1),
    )
    second = SimpleNamespace(
        width=612, height=792, chars=[], extract_text=lambda: "y",
    )

    class FakePDF:
        pages = [first, second]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(cv.pdfplumber, "open", lambda _: FakePDF())
    with pytest.raises(CVResourceLimitError, match="text exceeds"):
        PdfPlumberCVTextExtractor().extract_text(file_path=path)



@pytest.mark.parametrize(
    ("width", "height"), [(50_000, 100), (0, 100), (612, -1)]
)
def test_rejects_unsupported_page_geometry_before_text_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int, height: int
) -> None:
    path = tmp_path / "synthetic-geometry.pdf"
    path.write_bytes(b"%PDF-test")

    def forbidden_extract() -> str:
        raise AssertionError("text extraction must not run on oversized pages")

    page = SimpleNamespace(
        width=width, height=height, chars=[], extract_text=forbidden_extract
    )

    class FakePDF:
        pages = [page]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(cv.pdfplumber, "open", lambda _: FakePDF())
    with pytest.raises(CVResourceLimitError, match="oversized PDF page"):
        PdfPlumberCVTextExtractor().extract_text(file_path=path)


def test_excessive_glyph_count_rejected_before_text_extraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "synthetic-glyphs.pdf"
    path.write_bytes(b"%PDF-test")

    def forbidden_extract() -> str:
        raise AssertionError("text extraction must not run after glyph budget")

    page = SimpleNamespace(
        width=612, height=792, chars=[None] * (cv.MAX_CV_TEXT_CHARS + 1),
        extract_text=forbidden_extract,
    )

    class FakePDF:
        pages = [page]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(cv.pdfplumber, "open", lambda _: FakePDF())
    with pytest.raises(CVResourceLimitError, match="text exceeds"):
        PdfPlumberCVTextExtractor().extract_text(file_path=path)
