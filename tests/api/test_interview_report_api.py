"""End-of-interview report API (Faz 1 step 8)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.api.security.production_exposure_boundary import production_route_allowed  # noqa: E402
from src.config.settings import settings  # noqa: E402
from src.infrastructure.containers.service_container import ServiceContainer  # noqa: E402
from tests.api.test_interview_history_api import STRONG, run_interview  # noqa: E402
from tests.api.test_interview_ownership_api import BASE, app_on, auth  # noqa: E402

BANK_CATEGORIES = {
    "llm_fundamentals",
    "prompt_engineering",
    "rag",
    "vector_databases",
    "langchain_agents",
    "mlops",
    "evaluation",
    "fine_tuning",
}


def report(client: TestClient, session_id: str, headers: dict[str, str] | None = None):
    return client.get(f"{BASE}/{session_id}/report", headers=headers or {})


def test_report_covers_every_category_and_plans_the_weak_ones(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        session_id = run_interview(client, auth(), answers=["not sure"] * 3 + [STRONG] * 2)
        body = report(client, session_id, auth()).json()

    assert body["market_source"] == "question_bank_prior"  # no JobIntel data in tests
    assert {c["category"] for c in body["categories"]} == BANK_CATEGORIES
    assert sum(c["answered"] for c in body["categories"]) == 5
    assert 0 < body["market_coverage"] < 1 and 0 <= body["market_alignment"] <= 100
    assert 1 <= len(body["plan"]) <= 3
    weak = [p for p in body["plan"] if p["kind"] == "weak"]
    assert weak and all(p["score"] < 7 for p in weak)
    assert any(p["study_keywords"] for p in weak)  # the keyword evaluator reports gaps
    priorities = [p["priority"] for p in body["plan"]]
    assert priorities == sorted(priorities, reverse=True)


def test_report_shows_change_against_earlier_interviews(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        first = run_interview(client, auth(), answers=["not sure"] * 8)
        second = run_interview(client, auth(), answers=[STRONG] * 8)
        run_interview(client, auth(subject="bob"), answers=[STRONG] * 8)  # not mine
        earlier = report(client, first, auth()).json()
        later = report(client, second, auth()).json()

    assert all(c["previous_score"] is None for c in earlier["categories"])
    rag = next(c for c in later["categories"] if c["category"] == "rag")
    assert rag["previous_score"] is not None and rag["change"] > 0


def test_report_is_owner_only(tmp_path: Path) -> None:
    with app_on(tmp_path) as client:
        session_id = run_interview(client, auth(), answers=["x"])
        assert report(client, session_id).status_code == 401
        assert report(client, session_id, auth(subject="bob")).status_code == 404
        assert report(client, "missing-id", auth()).status_code == 404


def test_demo_mode_report_without_trend(tmp_path: Path) -> None:
    container = ServiceContainer(
        use_semantic_retrieval=False,
        market_data_directory="/nonexistent-market-data",
        interview_db_path=tmp_path / "interviews.sqlite",
    )
    with TestClient(create_app(container_factory=lambda: container)) as client:
        started = client.post(BASE, json={"max_questions": 1}).json()
        client.post(f"{BASE}/{started['session_id']}/answers", json={"answer": STRONG})
        body = report(client, started["session_id"]).json()

    assert body["overall_score"] is not None
    assert all(c["previous_score"] is None for c in body["categories"])


def test_report_is_exposed_in_production_for_owners(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert production_route_allowed("GET", "/api/v1/interview/sessions/abc_123/report")
    assert not production_route_allowed("POST", "/api/v1/interview/sessions/abc_123/report")
    assert not production_route_allowed("GET", "/api/v1/interview/sessions/a/b/report")
    monkeypatch.setattr(settings, "ENV", "production")
    with app_on(tmp_path) as client:
        session_id = run_interview(client, auth(), answers=["x"])
        assert report(client, session_id, auth()).status_code == 200
        assert report(client, session_id).status_code == 401


def test_report_uses_job_postings_and_their_skills(tmp_path: Path) -> None:
    from tests.api.test_market_integration import FINE_TUNING_MARKET, write_snapshot

    write_snapshot(tmp_path, FINE_TUNING_MARKET)
    container = ServiceContainer(
        use_semantic_retrieval=False, market_data_directory=tmp_path, interview_db_path=None
    )
    with TestClient(create_app(container_factory=lambda: container)) as client:
        started = client.post(BASE, json={"max_questions": 1}).json()
        client.post(f"{BASE}/{started['session_id']}/answers", json={"answer": "no idea"})
        market = client.get("/api/v1/market").json()
        body = report(client, started["session_id"]).json()

    assert body["market_source"] == "job_postings"
    weights = {c["category"]: c["market_weight"] for c in body["categories"]}
    measured = {c["category"]: c["weight"] for c in market["categories"]}
    assert weights["fine_tuning"] == measured["fine_tuning"] == 0.75  # 3 of 4 postings
    fine_tuning = next(p for p in body["plan"] if p["category"] == "fine_tuning")
    skills = next(c["top_skills"] for c in market["categories"] if c["category"] == "fine_tuning")
    assert fine_tuning["market_skills"] == skills[:5] and skills


def test_no_baseline_when_the_interview_is_outside_the_loaded_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import src.api.routes.interview_routes as routes

    with app_on(tmp_path) as client:
        oldest = run_interview(client, auth(), answers=["not sure"] * 8)
        run_interview(client, auth(), answers=[STRONG] * 8)  # later interview
        for limit in ("HISTORY_LIMIT", "REVIEW_SESSION_LIMIT"):
            monkeypatch.setattr(routes, limit, 1)  # only the newest interview loads
        body = report(client, oldest, auth()).json()

    # Never compare the oldest interview with a later one.
    assert all(c["previous_score"] is None and c["change"] is None for c in body["categories"])
