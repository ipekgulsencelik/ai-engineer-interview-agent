"""API authentication and interview ownership."""

from __future__ import annotations


import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from src.api.app import create_app  # noqa: E402
from src.infrastructure.containers.service_container import (  # noqa: E402
    ServiceContainer,
)

AUTH = "/api/v1/auth"
INTERVIEWS = "/api/v1/interview/sessions"
PASSWORD = "correct horse battery"


@pytest.fixture()
def client():
    container = ServiceContainer(
        use_semantic_retrieval=False,
        market_data_directory="/nonexistent-market-data",
        interview_db_path=None,
        app_db_path=None,
    )
    with TestClient(create_app(container_factory=lambda: container)) as c:
        c.container = container  # type: ignore[attr-defined]
        yield c


def register(c: TestClient, username: str) -> dict[str, str]:
    r = c.post(f"{AUTH}/register", json={"username": username, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", INTERVIEWS),
        ("post", f"{INTERVIEWS}/x/answers"),
        ("get", f"{INTERVIEWS}/x"),
        ("post", "/api/v1/cv/analyze"),
        ("get", f"{AUTH}/me"),
        ("delete", f"{AUTH}/me"),
    ],
)
def test_protected_endpoints_require_a_token(client, method, path) -> None:
    response = getattr(client, method)(path)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_public_endpoints_stay_public(client) -> None:
    assert client.get("/api/v1/health/").status_code == 200
    assert client.get("/api/v1/market").status_code == 200


def test_register_login_me_logout(client) -> None:
    headers = register(client, "ada")
    assert client.get(f"{AUTH}/me", headers=headers).json()["username"] == "ada"

    login = client.post(f"{AUTH}/login", json={"username": "ada", "password": PASSWORD})
    assert login.status_code == 200
    second = {"Authorization": f"Bearer {login.json()['access_token']}"}

    assert client.post(f"{AUTH}/logout", headers=headers).status_code == 204
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 401
    assert client.get(f"{AUTH}/me", headers=second).status_code == 200


def test_registration_errors(client) -> None:
    register(client, "ada")
    assert client.post(f"{AUTH}/register", json={"username": "ada", "password": PASSWORD}).status_code == 409
    assert client.post(f"{AUTH}/register", json={"username": "bob", "password": "short"}).status_code == 422
    assert client.post(f"{AUTH}/register", json={"username": "x", "password": PASSWORD}).status_code == 422


def test_wrong_password_then_lockout(client) -> None:
    register(client, "ada")
    for _ in range(5):
        r = client.post(f"{AUTH}/login", json={"username": "ada", "password": "wrong password!"})
        assert r.status_code == 401
    locked = client.post(f"{AUTH}/login", json={"username": "ada", "password": PASSWORD})
    assert locked.status_code == 429


def test_users_cannot_see_each_others_interviews(client) -> None:
    ada = register(client, "ada")
    bob = register(client, "bob")
    session_id = client.post(INTERVIEWS, json={"max_questions": 3}, headers=ada).json()["session_id"]

    assert client.get(f"{INTERVIEWS}/{session_id}", headers=ada).status_code == 200
    # Same response as a non-existent id: bob cannot even confirm it exists.
    assert client.get(f"{INTERVIEWS}/{session_id}", headers=bob).status_code == 404
    assert client.get(f"{INTERVIEWS}/does-not-exist", headers=bob).status_code == 404
    answer = client.post(f"{INTERVIEWS}/{session_id}/answers", json={"answer": "hijack"}, headers=bob)
    assert answer.status_code == 404
    assert client.get(f"{INTERVIEWS}/{session_id}", headers=ada).json()["progress"]["answered"] == 0


def test_deleting_the_account_erases_its_interviews(client) -> None:
    ada = register(client, "ada")
    session_id = client.post(INTERVIEWS, json={"max_questions": 3}, headers=ada).json()["session_id"]
    client.post(f"{INTERVIEWS}/{session_id}/answers", json={"answer": "personal answer"}, headers=ada)

    assert client.delete(f"{AUTH}/me", headers=ada).status_code == 204

    assert client.get(f"{AUTH}/me", headers=ada).status_code == 401
    graph = client.container.interview_graph  # type: ignore[attr-defined]
    assert not graph.graph.get_state({"configurable": {"thread_id": session_id}}).values
    assert client.post(f"{AUTH}/login", json={"username": "ada", "password": PASSWORD}).status_code == 401
