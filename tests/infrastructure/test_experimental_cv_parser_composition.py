"""The isolated CV parser can only be selected explicitly in local Linux mode."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from src.config.settings import settings
from src.infrastructure.containers.cv_container import CVContainer
from src.infrastructure.containers.service_container import ServiceContainer


def test_local_pdf_extractor_remains_default() -> None:
    from src.infrastructure.cv.pdfplumber_cv_text_extractor import (
        PdfPlumberCVTextExtractor,
    )

    assert isinstance(CVContainer().cv_text_extractor, PdfPlumberCVTextExtractor)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker only")
def test_explicit_experimental_mode_uses_port_compatible_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.infrastructure.cv.isolated_cv_text_extractor import (
        IsolatedCVTextExtractor,
    )

    monkeypatch.setattr(settings, "ENV", "development")
    container = ServiceContainer(
        cv_parser_backend="isolated_experimental",
        use_semantic_retrieval=False,
        interview_db_path=None,
    )
    assert isinstance(container.cv.cv_text_extractor, IsolatedCVTextExtractor)


@pytest.mark.parametrize("environment", ["production", " PROd ", "staging"])
def test_experimental_parser_is_forbidden_outside_development(
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
) -> None:
    monkeypatch.setattr(settings, "ENV", environment)
    with pytest.raises(RuntimeError, match="development-only"):
        ServiceContainer(cv_parser_backend="isolated_experimental")
    with pytest.raises(RuntimeError, match="development-only"):
        CVContainer(parser_backend="isolated_experimental")


def test_invalid_parser_backends_fail_closed() -> None:
    with pytest.raises(ValueError, match="Unsupported CV parser backend"):
        CVContainer(parser_backend="unknown")  # type: ignore[arg-type]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker only")
def test_opted_in_local_http_cv_analysis_uses_isolated_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from src.api.app import create_app
    from tests.helpers.pdf_factory import text_pdf

    monkeypatch.setattr(settings, "ENV", "development")

    def factory() -> ServiceContainer:
        return ServiceContainer(
            cv_parser_backend="isolated_experimental",
            use_semantic_retrieval=False,
            market_data_directory=tmp_path / "market",
            interview_db_path=None,
        )

    with TestClient(create_app(container_factory=factory)) as client:
        response = client.post(
            "/api/v1/cv/analyze",
            files={"file": ("cv.pdf", text_pdf(["Python RAG"]), "application/pdf")},
        )

    assert response.status_code == 200, response.text
    assert "rag" in response.json()["matched_skills"]
