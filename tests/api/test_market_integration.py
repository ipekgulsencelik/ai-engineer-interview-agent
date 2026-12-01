"""JobIntel weights flow into question selection, CV gap order and /market."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from tests.helpers.api_client import AuthedTestClient as TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.application.services.market_analysis_service import (  # noqa: E402
    MarketAnalysisService,
)
from src.domain.market.market_snapshot import JobPosting  # noqa: E402
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)
from src.infrastructure.market.market_data_store import MarketDataStore  # noqa: E402
from tests.helpers.pdf_factory import text_pdf  # noqa: E402


def write_snapshot(directory: Path, descriptions: list[str], *, age_days: float = 0) -> None:
    now = datetime.now(UTC) - timedelta(days=age_days)
    postings = [JobPosting(title="AI Engineer", description=d) for d in descriptions]
    MarketDataStore(directory).save_snapshot(MarketAnalysisService().analyze(postings, now=now))


def client(market_dir: Path) -> TestClient:
    return TestClient(
        create_app(
            container_factory=lambda: ServiceContainer(
                use_semantic_retrieval=False,
                market_data_directory=market_dir,
                interview_db_path=None,
                app_db_path=None,
            )
        )
    )


FINE_TUNING_MARKET = ["Fine-tuning with LoRA", "QLoRA and PEFT", "RLHF and DPO", "RAG"]


def test_market_endpoint_without_data(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        body = c.get("/api/v1/market").json()

    assert body == {**body, "available": False, "stale": True, "categories": []}


def test_market_endpoint_reports_ranked_demand(tmp_path: Path) -> None:
    write_snapshot(tmp_path, FINE_TUNING_MARKET)

    with client(tmp_path) as c:
        body = c.get("/api/v1/market").json()

    assert body["available"] is True and body["stale"] is False
    assert body["posting_count"] == 4
    assert body["categories"][0] == {
        **body["categories"][0],
        "category": "fine_tuning",
        "weight": 0.75,
        "postings": 3,
    }


def test_old_snapshot_is_stale(tmp_path: Path) -> None:
    write_snapshot(tmp_path, FINE_TUNING_MARKET, age_days=8)

    with client(tmp_path) as c:
        assert c.get("/api/v1/market").json()["stale"] is True


def test_market_weights_drive_question_selection(tmp_path: Path) -> None:
    """Without a CV, the category in highest demand is asked first."""
    with client(tmp_path) as c:
        before = c.post("/api/v1/interview/sessions", json={"starting_level": "MID"}).json()
    assert before["question"]["category"] != "fine_tuning"  # bank prior: 0.50

    write_snapshot(tmp_path, FINE_TUNING_MARKET)
    with client(tmp_path) as c:
        after = c.post("/api/v1/interview/sessions", json={"starting_level": "MID"}).json()

    assert after["question"]["category"] == "fine_tuning"
    assert after["question"]["selection"]["market"] == 0.75


def test_new_weights_are_picked_up_without_restart(tmp_path: Path) -> None:
    write_snapshot(tmp_path, ["RAG with Pinecone", "RAG and reranking"])
    with client(tmp_path) as c:
        first = c.post("/api/v1/interview/sessions", json={"starting_level": "MID"}).json()
        write_snapshot(tmp_path, FINE_TUNING_MARKET)
        second = c.post("/api/v1/interview/sessions", json={"starting_level": "MID"}).json()

    assert first["question"]["category"] == "rag"
    assert second["question"]["category"] == "fine_tuning"


def test_cv_gaps_are_ordered_by_market_demand(tmp_path: Path) -> None:
    write_snapshot(tmp_path, FINE_TUNING_MARKET)
    cv = text_pdf(["Junior developer", "Python and Docker"])

    with client(tmp_path) as c:
        body = c.post(
            "/api/v1/cv/analyze", files={"file": ("cv.pdf", cv, "application/pdf")}
        ).json()

    assert body["recommended_focus_areas"][0] == "fine_tuning"
    assert body["recommended_focus_areas"][1] == "rag"


def test_selection_states_where_the_market_weight_comes_from(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        prior = c.post("/api/v1/interview/sessions", json={}).json()["question"]["selection"]
    write_snapshot(tmp_path, FINE_TUNING_MARKET)
    with client(tmp_path) as c:
        measured = c.post("/api/v1/interview/sessions", json={}).json()["question"]["selection"]

    assert prior["market_source"] == "question_bank_prior"
    assert measured["market_source"] == "job_postings"
