"""CV upload -> profile -> category gap, over HTTP."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pdfplumber")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.api.storage import cv_upload_file_storage  # noqa: E402
from src.application.models.llm_response import LLMResponse  # noqa: E402
from src.application.ports.llm_client import LLMClient  # noqa: E402
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)
from tests.helpers.pdf_factory import text_pdf  # noqa: E402

URL = "/api/v1/cv/analyze"
CV_LINES = [
    "Jane Doe - AI Engineer",
    "3+ years of professional experience building LLM products.",
    "Acme Corp, ML Engineer, 2021 - Present",
    "Built RAG pipelines with LangChain and Pinecone.",
    "Deployed services with Docker and GitHub Actions.",
]


class FakeLLM(LLMClient):
    def __init__(self, text: str) -> None:
        self.text = text
        self.prompts: list[str] = []

    def generate(self, *, request):
        self.prompts.append(request.prompt)
        return LLMResponse(text=self.text)


def client(**kwargs) -> TestClient:
    kwargs.setdefault("use_semantic_retrieval", False)
    kwargs.setdefault("market_data_directory", "/nonexistent-market-data")
    kwargs.setdefault("interview_db_path", None)
    return TestClient(create_app(container_factory=lambda: ServiceContainer(**kwargs)))


def upload(c: TestClient, content: bytes, name: str = "cv.pdf"):
    return c.post(URL, files={"file": (name, content, "application/pdf")})


def test_offline_analysis_maps_cv_to_categories() -> None:
    with client() as c:
        response = upload(c, text_pdf(CV_LINES))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["detected_level"] == "MID"
    assert body["years_of_experience"] == 3.0
    assert {"rag", "langchain_agents", "vector_databases", "mlops"} <= set(body["matched_skills"])
    assert body["missing_skills"] == ["prompt_engineering", "evaluation", "fine_tuning"]
    assert body["recommended_focus_areas"] == body["missing_skills"]
    assert body["category_evidence"]["vector_databases"] == ["pinecone"]


def test_cv_without_experience_is_junior_not_an_error() -> None:
    with client() as c:
        response = upload(c, text_pdf(["Student", "Interested in RAG and prompt engineering"]))

    assert response.status_code == 200, response.text
    assert response.json()["detected_level"] == "JR"
    assert response.json()["years_of_experience"] == 0.0


def test_llm_profile_is_used_when_configured() -> None:
    llm = FakeLLM(
        json.dumps(
            {
                "detected_level": "senior",
                "years_of_experience": 6,
                "skills": ["LangGraph", "QLoRA", "RAGAS"],
                "weak_skills": ["QLoRA"],
            }
        )
    )
    with client(llm_client_factory=lambda: llm) as c:
        body = upload(c, text_pdf(CV_LINES)).json()

    assert body["detected_level"] == "SENIOR"
    assert body["recommended_focus_areas"][0] == "fine_tuning"
    assert "Jane Doe" in llm.prompts[0]


def test_unusable_llm_output_falls_back_to_offline_extraction() -> None:
    with client(llm_client_factory=lambda: FakeLLM("sorry, I cannot")) as c:
        body = upload(c, text_pdf(CV_LINES)).json()

    assert body["detected_level"] == "MID"
    assert "rag" in body["matched_skills"]


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"", 400),
        (b"hello, not a pdf", 400),
        (b"%PDF-1.4 broken body", 422),
    ],
)
def test_bad_uploads_are_client_errors(content: bytes, expected: int) -> None:
    with client() as c:
        assert upload(c, content).status_code == expected


def test_oversized_upload_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(cv_upload_file_storage, "MAX_CV_BYTES", 1024)
    monkeypatch.setattr(
        cv_upload_file_storage.CVUploadStorage.read_limited,
        "__kwdefaults__",
        {"limit": 1024},
    )
    with client() as c:
        assert upload(c, text_pdf(CV_LINES * 20, pages=3)).status_code == 413


def test_uploaded_cv_is_deleted_after_analysis() -> None:
    before = set(Path(tempfile.gettempdir()).glob("cv-*.pdf"))
    with client() as c:
        upload(c, text_pdf(CV_LINES))
        upload(c, b"%PDF-1.4 broken body")
    after = set(Path(tempfile.gettempdir()).glob("cv-*.pdf"))

    assert after <= before


def test_pdf_with_more_than_ten_pages_is_rejected_not_silently_truncated() -> None:
    with client() as c:
        response = upload(c, text_pdf(["Candidate with RAG skills"], pages=11))
    assert response.status_code == 400
    assert "too many pages" in response.json()["detail"].lower()


def test_oversized_pdf_text_is_refused_before_skill_extraction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.infrastructure.cv import pdfplumber_cv_text_extractor

    monkeypatch.setattr(pdfplumber_cv_text_extractor, "MAX_CV_EXTRACTED_CHARS", 20)
    with client() as c:
        response = upload(c, text_pdf(["Technical CV with LangChain and Docker"]))
    assert response.status_code == 400
    assert "too long" in response.json()["detail"].lower()


def test_oversized_pdf_page_geometry_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.infrastructure.cv import pdfplumber_cv_text_extractor

    monkeypatch.setattr(pdfplumber_cv_text_extractor, "MAX_CV_PAGE_AREA", 1000)
    with client() as c:
        response = upload(c, text_pdf(["Candidate engineer"]))
    assert response.status_code == 400
    assert "oversized pdf page" in response.json()["detail"].lower()
