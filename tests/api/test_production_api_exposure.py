"""Production API exposure gate: never expose unauthorized candidate routes."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.api.app import create_app
from src.api.security.production_exposure_boundary import (
    production_route_allowed,
)
from src.config.settings import settings
from src.infrastructure.containers.service_container import ServiceContainer
from tests.api.test_interview_ownership_api import KEY, auth


def _app_on(folder: Path, *, secure: bool) -> TestClient:
    def factory() -> ServiceContainer:
        return ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory=folder / "missing-market",
            interview_db_path=folder / "interviews.sqlite",
            interview_auth_enabled=secure,
            interview_auth_key=KEY if secure else None,
            interview_ownership_db_path=folder / "owners.sqlite",
        )

    return TestClient(create_app(container_factory=factory))


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("GET", "/api/v1/health/", True),
        ("HEAD", "/api/v1/health/", False),
        ("POST", "/api/v1/interview/sessions", True),
        ("GET", "/api/v1/interview/sessions/abc-_123", True),
        ("POST", "/api/v1/interview/sessions/abc-_123/answers", True),
        ("DELETE", "/api/v1/interview/sessions/abc-_123", True),
        ("GET", "/api/v1/interview/sessions", True),
        ("GET", "/api/v1/interview/progress", True),
        ("POST", "/api/v1/interview/progress", False),
        ("GET", "/api/v1/interview/reviews", True),
        ("POST", "/api/v1/interview/reviews", False),
        ("DELETE", "/api/v1/interview/sessions", False),
        ("GET", "/api/v1/interview/sessions/", False),
        ("GET", "/api/v1/interview/progress/extra", False),
        ("POST", "/api/v1/interview/sessions/abc-_123", False),
        ("GET", "/api/v1/interview/sessions/id/answers", False),
        ("POST", "/api/v1/interview/sessions/id/extra", False),
        ("GET", "/api/v1/interview/sessions/id/answer/extra", False),
        ("GET", "/api/v1/interview/session/id", False),
        ("POST", "/api/v1/cv/analyze", False),
        ("POST", "/api/v1/evaluations", False),
        ("POST", "/api/v1/retrieval/next-question", False),
        ("GET", "/api/v1/market", False),
        ("GET", "/api/v1/evaluation/dashboard", False),
        ("GET", "/openapi.json", False),
        ("GET", "/docs", False),
        ("GET", "/redoc", False),
        ("GET", "/api/v1/interview/sessions/bad%2Fid", False),
        ("GET", "/api/v1/interview/sessions/bad.id", False),
        ("POST", "/api/v1/interview/sessions/id/answers/extra", False),
    ],
)
def test_explicit_production_http_allowlist(
    method: str, path: str, expected: bool
) -> None:
    assert production_route_allowed(method, path) is expected


@pytest.mark.parametrize(
    "env", ["production", "prod", "PRODUCTION", " production ", " ProD\t"]
)
def test_production_denies_unowned_routes_and_allows_owner_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    monkeypatch.setattr(settings, "ENV", env)
    with _app_on(tmp_path, secure=True) as client:
        assert client.get("/api/v1/health/").status_code == 200

        # Denied *before* request parsing, dependencies or CV upload.
        for method, path in (
            ("post", "/api/v1/cv/analyze"),
            ("post", "/api/v1/evaluations"),
            ("post", "/api/v1/retrieval/next-question"),
            ("get", "/api/v1/market"),
            ("get", "/openapi.json"),
            ("get", "/docs"),
            ("get", "/redoc"),
            ("get", "/api/v1/interview/unknown-feature"),
        ):
            response = getattr(client, method)(path)
            assert response.status_code == 404, (method, path, response.text)

        started_without_auth = client.post(
            "/api/v1/interview/sessions", json={"max_questions": 2}
        )
        assert started_without_auth.status_code == 401

        started = client.post(
            "/api/v1/interview/sessions",
            json={"max_questions": 2}, headers=auth()
        )
        assert started.status_code == 201, started.text
        session_id = started.json()["session_id"]
        assert client.get(
            f"/api/v1/interview/sessions/{session_id}", headers=auth()
        ).status_code == 200
        assert client.get(
            f"/api/v1/interview/sessions/{session_id}",
            headers=auth(subject="other-user"),
        ).status_code == 404
        assert client.post(
            f"/api/v1/interview/sessions/{session_id}/answers",
            headers=auth(),
            json={"answer": "safe answer"},
        ).status_code == 200

        # History and progress are reachable, but only with a verified owner.
        for path in (
            "/api/v1/interview/sessions",
            "/api/v1/interview/progress",
            "/api/v1/interview/reviews",
        ):
            assert client.get(path).status_code == 401
            assert client.get(path, headers=auth()).status_code == 200
        mine = client.get("/api/v1/interview/sessions", headers=auth()).json()
        others = client.get(
            "/api/v1/interview/sessions", headers=auth(subject="other-user")
        ).json()
        assert [i["session_id"] for i in mine["interviews"]] == [session_id]
        assert others["interviews"] == []


def test_unknown_future_endpoint_is_not_implicitly_exposed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ENV", "production")
    app = create_app(
        container_factory=lambda: ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory=tmp_path / "missing-market",
            interview_auth_enabled=True,
            interview_auth_key=KEY,
            interview_ownership_db_path=tmp_path / "owners.sqlite",
            interview_db_path=tmp_path / "interviews.sqlite",
        )
    )

    @app.get("/api/v1/interview/unauthorized-new-feature")
    def insecure_new_endpoint() -> dict[str, bool]:
        raise AssertionError("Production middleware did not block future route")

    with TestClient(app) as client:
        assert client.get(
            "/api/v1/interview/unauthorized-new-feature"
        ).status_code == 404


def test_local_demo_endpoints_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ENV", "development")
    with _app_on(tmp_path, secure=False) as client:
        assert client.get("/api/v1/health/").status_code == 200
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200
        response = client.get("/api/v1/market")
        assert response.status_code == 200, response.text


def test_production_does_not_expose_future_websocket_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ENV", "production")
    app = create_app(
        container_factory=lambda: ServiceContainer(
            use_semantic_retrieval=False,
            market_data_directory=tmp_path / "missing-market",
            interview_auth_enabled=True,
            interview_auth_key=KEY,
            interview_db_path=tmp_path / "interviews.sqlite",
            interview_ownership_db_path=tmp_path / "owners.sqlite",
        )
    )

    @app.websocket("/api/v1/interview/private-stream")
    async def insecure_new_websocket() -> None:
        raise AssertionError("Unprotected websocket route was reached")

    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/api/v1/interview/private-stream"):
                pass
        assert exc.value.code == 1008


@pytest.mark.parametrize(
    "env", ["production", "prod", "PRODUCTION", " production ", "\t ProD  "]
)
def test_every_production_alias_requires_auth_at_startup(
    monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    """Regression: exposure gate and startup check must share normalization."""
    monkeypatch.setattr(settings, "ENV", env)
    with pytest.raises(RuntimeError, match="required in production"):
        ServiceContainer(interview_auth_enabled=False)
