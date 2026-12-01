"""Transport size budgeting for authenticated CV multipart uploads."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.api.security.bounded_cv_request import (
    CV_HTTP_BODY_MAX_BYTES,
    CVRequestBodyMalformed,
    CVRequestBodyTooLarge,
    replay_spooled_cv_body,
    spool_cv_body,
    open_private_cv_spool,
)
from src.api.security.candidate_body_gate import CandidateDataAuthenticationMiddleware
from src.infrastructure.containers.service_container import ServiceContainer
from tests.api.test_interview_ownership_api import KEY, auth


def test_body_spool_rejects_actual_bytes_without_trusting_content_length() -> None:
    messages = iter([
        {"type": "http.request", "body": b"a" * 10, "more_body": True},
        {"type": "http.request", "body": b"b" * 8, "more_body": False},
    ])

    async def receive():
        return next(messages)

    with open_private_cv_spool() as sink:
        with pytest.raises(CVRequestBodyTooLarge):
            asyncio.run(spool_cv_body(receive, sink, max_bytes=16))
        # The denied request never reaches the downstream multipart parser.
        assert sink.tell() <= 16


def test_empty_and_multichunk_requests_replay_exact_bytes() -> None:
    async def read_once(pieces):
        chunks = iter(pieces)

        async def receive():
            return next(chunks)

        with open_private_cv_spool() as sink:
            n = await spool_cv_body(receive, sink)
            assert n == sum(len(x["body"]) for x in pieces)
            replay = replay_spooled_cv_body(receive, sink, length=n)
            out = bytearray()
            while True:
                item = await replay()
                out.extend(item["body"])
                if not item["more_body"]:
                    return bytes(out)

    assert asyncio.run(read_once([
        {"type": "http.request", "body": b"abc", "more_body": True},
        {"type": "http.request", "body": b"def", "more_body": False},
    ])) == b"abcdef"
    assert asyncio.run(read_once([
        {"type": "http.request", "body": b"", "more_body": False}
    ])) == b""


@pytest.mark.parametrize(
    "message",
    [
        {"type": "http.disconnect"},
        {"type": "http.request", "body": "not bytes", "more_body": False},
    ],
)
def test_malformed_or_disconnected_stream_is_not_accepted(message: dict) -> None:
    async def receive():
        return message

    with open_private_cv_spool() as sink:
        with pytest.raises(CVRequestBodyMalformed):
            asyncio.run(spool_cv_body(receive, sink))


def test_excessive_fragmentation_is_bounded() -> None:
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": True}

    with open_private_cv_spool() as sink:
        with pytest.raises(CVRequestBodyMalformed):
            asyncio.run(spool_cv_body(receive, sink, max_messages=3))


def _test_container(folder: Path) -> ServiceContainer:
    return ServiceContainer(
        use_semantic_retrieval=False,
        interview_auth_enabled=True,
        interview_auth_key=KEY,
        interview_db_path=folder / "interviews.sqlite",
        interview_ownership_db_path=folder / "owners.sqlite",
    )


def _scope(container: ServiceContainer, headers: list[tuple[bytes, bytes]]):
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "path": "/api/v1/cv/analyze",
        "root_path": "",
        "headers": headers,
        "query_string": b"",
        "app": SimpleNamespace(state=SimpleNamespace(container=container)),
    }


def test_chunked_oversize_is_denied_before_candidate_processing(
    tmp_path: Path,
) -> None:
    container = _test_container(tmp_path)
    events = []
    pieces = iter([
        {"type": "http.request", "body": b"Z" * CV_HTTP_BODY_MAX_BYTES, "more_body": True},
        {"type": "http.request", "body": b"!", "more_body": False},
    ])
    reads = 0

    async def receive():
        nonlocal reads
        reads += 1
        return next(pieces)

    async def send(msg):
        events.append(msg)

    async def forbidden_app(*args):
        raise AssertionError("Oversized body reached multipart processing")

    middleware = CandidateDataAuthenticationMiddleware(forbidden_app)
    headers = [(b"authorization", auth()["Authorization"].encode("ascii"))]
    asyncio.run(middleware(_scope(container, headers), receive, send))
    assert events[0]["status"] == 413
    assert reads == 2


def test_valid_chunked_cv_body_is_replayed_without_modification(
    tmp_path: Path,
) -> None:
    container = _test_container(tmp_path)
    expected = b"%PDF-small-synthetic-payload"
    pieces = iter([
        {"type": "http.request", "body": expected[:9], "more_body": True},
        {"type": "http.request", "body": expected[9:], "more_body": False},
    ])
    events = []
    seen = []

    async def receive():
        return next(pieces)

    async def send(msg):
        events.append(msg)

    async def consuming_app(scope, request_receive, response_send):
        collected = bytearray()
        while True:
            message = await request_receive()
            collected.extend(message["body"])
            if not message.get("more_body", False):
                break
        seen.append(bytes(collected))
        await response_send({
            "type": "http.response.start", "status": 204, "headers": []
        })
        await response_send({"type": "http.response.body", "body": b""})

    middleware = CandidateDataAuthenticationMiddleware(consuming_app)
    headers = [(b"authorization", auth()["Authorization"].encode("ascii"))]
    asyncio.run(middleware(_scope(container, headers), receive, send))
    assert seen == [expected]
    assert events[0]["status"] == 204


def test_spooled_file_never_exceeds_memory_budget() -> None:
    from src.api.security.bounded_cv_request import CV_BODY_SPOOL_MEMORY_BYTES

    with open_private_cv_spool() as sink:
        sink.write(b"x" * (CV_BODY_SPOOL_MEMORY_BYTES + 1))
        assert sink.tell() == CV_BODY_SPOOL_MEMORY_BYTES + 1
        assert getattr(sink, "_rolled", False) is True



def test_spool_reads_and_writes_run_off_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rollover-capable I/O must run through a worker, including replay."""
    from src.api.security import bounded_cv_request as buffering

    real_run = buffering.run_in_threadpool
    operations: list[str] = []

    async def observed_run(func, *args, **kwargs):
        operations.append(func.__name__)
        return await real_run(func, *args, **kwargs)

    monkeypatch.setattr(buffering, "run_in_threadpool", observed_run)

    async def scenario() -> None:
        payload = b"x" * (buffering.CV_BODY_SPOOL_MEMORY_BYTES + 1)
        messages = iter([
            {"type": "http.request", "body": payload, "more_body": False},
        ])

        async def receive():
            return next(messages)

        with open_private_cv_spool() as spool:
            length = await spool_cv_body(receive, spool)
            assert getattr(spool, "_rolled", False) is True
            replay = replay_spooled_cv_body(receive, spool, length=length)
            received = bytearray()
            while True:
                message = await replay()
                received.extend(message["body"])
                if not message["more_body"]:
                    break
            assert bytes(received) == payload

    asyncio.run(scenario())
    assert "write" in operations
    assert "seek" in operations
    assert "read" in operations


def test_middleware_closes_spooled_upload_via_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.api.security import candidate_body_gate as gate

    real_run = gate.run_in_threadpool
    closed: list[str] = []

    async def observed_run(func, *args, **kwargs):
        if func.__name__ == "close":
            closed.append("worker-close")
        return await real_run(func, *args, **kwargs)

    monkeypatch.setattr(gate, "run_in_threadpool", observed_run)
    container = _test_container(tmp_path)
    messages = iter([
        {"type": "http.request", "body": b"%PDF-test", "more_body": False}
    ])
    responses: list[dict] = []

    async def receive():
        return next(messages)

    async def send(message):
        responses.append(message)

    async def consuming_app(scope, child_receive, child_send):
        await child_receive()
        await child_send({
            "type": "http.response.start", "status": 204, "headers": []
        })
        await child_send({"type": "http.response.body", "body": b""})

    middleware = CandidateDataAuthenticationMiddleware(consuming_app)
    headers = [(b"authorization", auth()["Authorization"].encode("ascii"))]
    asyncio.run(middleware(_scope(container, headers), receive, send))
    assert responses[0]["status"] == 204
    assert closed == ["worker-close"]
