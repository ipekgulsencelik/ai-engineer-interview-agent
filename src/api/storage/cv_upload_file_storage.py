from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import UploadFile

MAX_CV_BYTES = 5 * 1024 * 1024
PDF_MAGIC = b"%PDF-"
READ_CHUNK = 64 * 1024


class CVUploadTooLargeError(ValueError):
    pass


class CVUploadStorage:
    """
    Writes an uploaded CV to a private temporary file for parsing.

    CVs are personal data: the file is readable only by this process' user
    (mkstemp, mode 0600) and is always deleted when the context exits, also on
    errors. Uploads larger than MAX_CV_BYTES or not starting with the PDF
    signature are rejected before anything is parsed.
    """

    @staticmethod
    @contextmanager
    def temporary_pdf(content: bytes) -> Iterator[Path]:
        if not content:
            raise ValueError("Uploaded CV file is empty.")
        if not content.startswith(PDF_MAGIC):
            raise ValueError("Uploaded CV must be a PDF file.")

        fd, name = tempfile.mkstemp(suffix=".pdf", prefix="cv-")
        path = Path(name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            yield path
        finally:
            path.unlink(missing_ok=True)

    @staticmethod
    async def read_limited(file: UploadFile, *, limit: int = MAX_CV_BYTES) -> bytes:
        chunks: list[bytes] = []
        size = 0
        while chunk := await file.read(READ_CHUNK):
            size += len(chunk)
            if size > limit:
                raise CVUploadTooLargeError(
                    f"CV file is larger than {limit // (1024 * 1024)} MB."
                )
            chunks.append(chunk)
        return b"".join(chunks)
