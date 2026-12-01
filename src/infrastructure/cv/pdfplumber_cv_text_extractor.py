from __future__ import annotations

from pathlib import Path

import pdfplumber

from src.application.ports.cv_text_extractor import (
    CVTextExtractor,
)
from src.infrastructure.validators.cv_file_validator import (
    CVFileValidator,
)


MAX_CV_PAGES = 10
MAX_CV_EXTRACTED_CHARS = 120_000
MAX_CV_PAGE_AREA = 4_000_000  # square PDF points; no giant page surfaces


class PdfPlumberCVTextExtractor(
    CVTextExtractor,
):
    """
    pdfplumber-based CV text extraction adapter.
    """

    def extract_text(
        self,
        *,
        file_path: str | Path,
    ) -> str:
        path = CVFileValidator.validate_pdf_file_path(
            file_path=file_path,
        )

        extracted_pages: list[str] = []

        with pdfplumber.open(path) as pdf:
            if len(pdf.pages) > MAX_CV_PAGES:
                raise ValueError("CV has too many pages.")

            remaining_chars = MAX_CV_EXTRACTED_CHARS
            for page in pdf.pages:
                if (
                    page.width <= 0
                    or page.height <= 0
                    or page.width * page.height > MAX_CV_PAGE_AREA
                ):
                    raise ValueError("CV contains an oversized PDF page.")
                # pdfminer materializes glyphs before extract_text(). Refuse
                # excessive glyph counts rather than generating huge prompts.
                if len(page.chars) > remaining_chars:
                    raise ValueError("CV extracted text is too long.")
                text = page.extract_text()
                if text and text.strip():
                    clean = text.strip()
                    if len(clean) > remaining_chars:
                        raise ValueError("CV extracted text is too long.")
                    remaining_chars -= len(clean)
                    extracted_pages.append(clean)

        extracted_text = "\n\n".join(
            extracted_pages,
        ).strip()

        if not extracted_text:
            raise ValueError(
                "No text could be extracted from CV."
            )

        return extracted_text