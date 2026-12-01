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
            # A CV is a few pages; bound the work on unexpected large files.
            for page in pdf.pages[:MAX_CV_PAGES]:
                text = page.extract_text()

                if text and text.strip():
                    extracted_pages.append(
                        text.strip()
                    )

        extracted_text = "\n\n".join(
            extracted_pages,
        ).strip()

        if not extracted_text:
            raise ValueError(
                "No text could be extracted from CV."
            )

        return extracted_text