"""The UI is gated behind sign-in; tokens stay in the user's session state."""

from __future__ import annotations

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402


def _app() -> None:
    import runpy

    import streamlit as st

    from src.ui.exceptions.api_client_error import APIClientError, APIUnauthorizedError
    from src.ui.services.api_client import APIClient

    calls = st.session_state.setdefault("calls", [])
    token = {
        "access_token": "tok-123",
        "token_type": "bearer",
        "expires_at": "2026-12-08T00:00:00Z",
        "user": {"id": "u1", "username": "ada", "created_at": "2026-12-01T00:00:00Z"},
    }

    def register(cls, **kw):
        calls.append(("register", kw["username"]))
        return token

    def login(cls, **kw):
        calls.append(("login", kw["username"]))
        if kw["password"] != "correct horse battery":
            raise APIClientError("Wrong username or password.", status_code=401)
        return token

    def market(cls):
        return {"available": False, "stale": True, "categories": []}

    def start(cls, **kw):
        # Exercise the real _with_auth path: the HTTP layer answers 401.
        from src.ui.services import api_client

        def rejected(**_):
            raise APIUnauthorizedError("Session expired. Sign in again.", status_code=401)

        return api_client._with_auth(rejected)

    APIClient.register = classmethod(register)  # type: ignore[method-assign]
    APIClient.login = classmethod(login)  # type: ignore[method-assign]
    APIClient.get_market = classmethod(market)  # type: ignore[method-assign]
    APIClient.start_interview = classmethod(start)  # type: ignore[method-assign]
    import importlib.util

    spec = importlib.util.find_spec("src.ui.app")
    assert spec is not None and spec.origin is not None
    runpy.run_path(spec.origin)


def test_signed_out_users_only_see_the_login_screen() -> None:
    at = AppTest.from_function(_app).run()

    assert not at.exception
    assert [t.label for t in at.tabs] == ["Sign in", "Create account"]
    assert not at.sidebar.radio  # no navigation before sign-in


def test_register_signs_in_and_shows_the_app() -> None:
    at = AppTest.from_function(_app).run()
    form = at.tabs[1]
    form.text_input[0].input("ada")
    form.text_input[1].input("correct horse battery")
    form.text_input[2].input("correct horse battery")
    form.button[0].click().run()

    assert not at.exception
    assert ("register", "ada") in at.session_state["calls"]
    assert at.session_state["auth"]["token"] == "tok-123"
    assert at.sidebar.radio and any("ada" in c.value for c in at.sidebar.caption)


def test_mismatched_passwords_are_caught_before_calling_the_api() -> None:
    at = AppTest.from_function(_app).run()
    form = at.tabs[1]
    form.text_input[0].input("ada")
    form.text_input[1].input("correct horse battery")
    form.text_input[2].input("different password")
    form.button[0].click().run()

    assert any("do not match" in e.value for e in at.error)
    assert at.session_state["calls"] == []


def test_wrong_password_shows_the_api_message() -> None:
    at = AppTest.from_function(_app).run()
    form = at.tabs[0]
    form.text_input[0].input("ada")
    form.text_input[1].input("wrong password!")
    form.button[0].click().run()

    assert any("Wrong username or password" in e.value for e in at.error)
    assert "auth" not in at.session_state


def test_expired_session_returns_to_login() -> None:
    at = AppTest.from_function(_app).run()
    form = at.tabs[0]
    form.text_input[0].input("ada")
    form.text_input[1].input("correct horse battery")
    form.button[0].click().run()
    assert "auth" in at.session_state

    at.sidebar.radio[0].set_value(at.sidebar.radio[0].options[1]).run()  # interview page
    next(b for b in at.button if b.label == "Start interview").click().run()

    assert not at.exception
    assert "auth" not in at.session_state
    assert [t.label for t in at.tabs] == ["Sign in", "Create account"]
    assert any("expired" in w.value for w in at.warning)
