"""PDF text extraction with explicit CV limits.

These are *application* safety limits. They bound pages and the text sent
to the skill extractor/LLM; they are not a CPU/time/memory sandbox for the
untrusted PDF parser. Production must additionally use process isolation.
"""

from __future__ import annotations

from pathlib import Path

import pdfplumber

from src.application.ports.cv_text_extractor import CVTextExtractor
from src.infrastructure.validators.cv_file_validator import CVFileValidator

MAX_CV_PAGES = 10
MAX_CV_TEXT_CHARS = 20_000
MAX_CV_PAGE_AREA = 4_000_000  # Maximum supported PDF page geometry


class CVResourceLimitError(ValueError):
    """PDF exceeds an explicitly supported resource limit."""


class PdfPlumberCVTextExtractor(CVTextExtractor):
    """Extract bounded CV text; reject instead of silently truncating PDFs."""

    def extract_text(self, *, file_path: str | Path) -> str:
        path = CVFileValidator.validate_pdf_file_path(file_path=file_path)
        extracted_pages: list[str] = []
        # Include the inter-page separators in the total text budget.
        text_length = 0

        with pdfplumber.open(path) as pdf:
            if len(pdf.pages) > MAX_CV_PAGES:
                raise CVResourceLimitError("CV contains too many PDF pages.")

            for page in pdf.pages:
                # Check geometry before text or glyph extraction. This does not
                # replace a sandbox with CPU/memory/time budgets.
                if (
                    page.width <= 0
                    or page.height <= 0
                    or page.width * page.height > MAX_CV_PAGE_AREA
                ):
                    raise CVResourceLimitError("CV contains an oversized PDF page.")
                if len(page.chars) > MAX_CV_TEXT_CHARS - text_length:
                    raise CVResourceLimitError(
                        "CV text exceeds the supported limit."
                    )
                text = page.extract_text()
                if not text:
                    continue
                stripped = text.strip()
                if not stripped:
                    continue
                text_length += len(stripped) + (2 if extracted_pages else 0)
                if text_length > MAX_CV_TEXT_CHARS:
                    raise CVResourceLimitError("CV text exceeds the supported limit.")
                extracted_pages.append(stripped)

        extracted_text = "\n\n".join(extracted_pages)
        if not extracted_text:
            raise ValueError("No text could be extracted from CV.")
        return extracted_text
