"""Child-process entry point for bounded PDF text extraction (Linux only)."""

from __future__ import annotations

import json
import resource
import sys


def _apply_limits() -> None:
    # Apply BEFORE importing the PDF parser.
    resource.setrlimit(resource.RLIMIT_CPU, (8, 9))
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def main() -> int:
    if len(sys.argv) != 2:
        return 2
    try:
        _apply_limits()
        from src.infrastructure.cv.pdfplumber_cv_text_extractor import (
            CVResourceLimitError,
            PdfPlumberCVTextExtractor,
        )

        try:
            value = PdfPlumberCVTextExtractor().extract_text(file_path=sys.argv[1])
        except CVResourceLimitError:
            print(json.dumps({"status": "limit"}))
            return 0
        except Exception:  # noqa: BLE001 - no sensitive parser errors on IPC
            print(json.dumps({"status": "invalid"}))
            return 0
        print(json.dumps({"status": "ok", "text": value}))
        return 0
    except Exception:  # noqa: BLE001 - never serialize document or traceback
        print(json.dumps({"status": "invalid"}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
