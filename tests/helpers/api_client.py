"""TestClient that signs up a user when entered and sends its bearer token."""

from __future__ import annotations

import itertools

from fastapi.testclient import TestClient

_counter = itertools.count()
PASSWORD = "test-password-123"


class AuthedTestClient(TestClient):
    def __enter__(self) -> AuthedTestClient:
        super().__enter__()
        self.sign_up(f"tester{next(_counter)}")
        return self

    def sign_up(self, username: str) -> str:
        response = self.post("/api/v1/auth/register", json={"username": username, "password": PASSWORD})
        assert response.status_code == 201, response.text
        token = response.json()["access_token"]
        self.headers["Authorization"] = f"Bearer {token}"
        return token

    def sign_in(self, username: str) -> str:
        response = self.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
        assert response.status_code == 200, response.text
        token = response.json()["access_token"]
        self.headers["Authorization"] = f"Bearer {token}"
        return token
