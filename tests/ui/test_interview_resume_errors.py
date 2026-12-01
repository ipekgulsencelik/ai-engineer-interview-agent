"""Resume errors must not destroy the sole interview resume reference."""

from __future__ import annotations

import requests
import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

from src.ui.exceptions.api_client_error import APIClientError  # noqa: E402
from src.ui.services.http_client import HTTPClient  # noqa: E402


def _unavailable_resume() -> None:
    from src.ui.exceptions.api_client_error import APIClientError
    from src.ui.pages.interview_page import InterviewPage
    from src.ui.services.api_client import APIClient

    APIClient.get_interview = classmethod(  # type: ignore[method-assign]
        lambda cls, **_: (_ for _ in ()).throw(APIClientError("Offline"))
    )
    InterviewPage.render()


def _missing_resume() -> None:
    from src.ui.exceptions.api_client_error import APIClientError
    from src.ui.pages.interview_page import InterviewPage
    from src.ui.services.api_client import APIClient

    APIClient.get_interview = classmethod(  # type: ignore[method-assign]
        lambda cls, **_: (_ for _ in ()).throw(
            APIClientError("Missing", status_code=404)
        )
    )
    APIClient.get_market = classmethod(  # type: ignore[method-assign]
        lambda cls: {"available": False, "stale": True, "categories": []}
    )
    InterviewPage.render()


def test_offline_restore_preserves_url_and_offers_retry() -> None:
    at = AppTest.from_function(_unavailable_resume)
    at.query_params["interview"] = "saved-session-01"
    at.run()
    assert not at.exception
    assert at.query_params["interview"] == "saved-session-01"
    assert any("resume link is preserved" in e.message for e in at.error)
    assert any(b.label == "Retry restoring interview" for b in at.button)
    at.button[0].click().run()
    assert at.query_params["interview"] == "saved-session-01"


def test_confirmed_404_clears_stale_url_and_shows_setup() -> None:
    at = AppTest.from_function(_missing_resume)
    at.query_params["interview"] = "not-found"
    at.run()
    assert not at.exception
    assert "interview" not in at.query_params
    assert any("could not be found" in msg.message for msg in at.info)
    assert any(b.label == "Start interview" for b in at.button)


def test_http_404_error_carries_status_code(monkeypatch) -> None:
    response = requests.Response()
    response.status_code = 404
    response.url = "http://127.0.0.1/api/v1/interview/sessions/missing"
    response._content = b'{"detail":"not found"}'
    monkeypatch.setattr(HTTPClient._session, "get", lambda *a, **kw: response)
    with pytest.raises(APIClientError) as raised:
        HTTPClient.get_json(url=response.url, timeout=2)
    assert raised.value.status_code == 404


def test_network_failure_has_no_http_status(monkeypatch) -> None:
    def offline(*args, **kwargs):
        raise requests.ConnectionError("unavailable")
    monkeypatch.setattr(HTTPClient._session, "get", offline)
    with pytest.raises(APIClientError) as raised:
        HTTPClient.get_json(url="http://127.0.0.1/interview", timeout=2)
    assert raised.value.status_code is None
