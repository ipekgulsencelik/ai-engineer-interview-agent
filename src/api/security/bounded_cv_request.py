"""Resource-bounded, confidential CV HTTP body preflight.

Read an authenticated candidate CV request into an OS-backed spooled buffer
*before* Starlette parses multipart. The memory budget is 1 MiB, while the
entire request (including multipart framing) is bounded to 6 MiB even when
Content-Length is missing or incorrect. No PDF data is logged or persisted
in application storage.
"""

from __future__ import annotations

import tempfile
from typing import BinaryIO

from starlette.concurrency import run_in_threadpool
from starlette.types import Message, Receive

CV_HTTP_BODY_MAX_BYTES = 6 * 1024 * 1024
CV_BODY_SPOOL_MEMORY_BYTES = 1024 * 1024
CV_BODY_REPLAY_CHUNK_BYTES = 64 * 1024
CV_BODY_MAX_MESSAGES = 8192


class CVRequestBodyTooLarge(ValueError):
    """CV multipart stream exceeds the fixed HTTP transport size budget."""


class CVRequestBodyMalformed(ValueError):
    """CV HTTP request stream violates bounded ASGI request conventions."""


async def spool_cv_body(
    receive: Receive,
    sink: BinaryIO,
    *,
    max_bytes: int = CV_HTTP_BODY_MAX_BYTES,
    max_messages: int = CV_BODY_MAX_MESSAGES,
) -> int:
    """Validate and spool an ASGI body without unbounded allocations."""
    total = 0
    for _ in range(max_messages):
        message: Message = await receive()
        if message.get("type") != "http.request":
            raise CVRequestBodyMalformed("CV upload stream ended unexpectedly.")
        fragment = message.get("body", b"")
        if not isinstance(fragment, bytes):
            raise CVRequestBodyMalformed("Invalid CV upload stream.")
        total += len(fragment)
        if total > max_bytes:
            raise CVRequestBodyTooLarge("CV upload request exceeds size limit.")
        if fragment:
            # SpooledTemporaryFile may roll onto disk on any write. Never
            # perform rollover or disk I/O on the ASGI event loop.
            await run_in_threadpool(sink.write, fragment)
        if not message.get("more_body", False):
            return total
    raise CVRequestBodyMalformed("CV upload request contains too many chunks.")


def replay_spooled_cv_body(
    receive: Receive,
    spool: BinaryIO,
    *,
    length: int,
) -> Receive:
    """Replay one validated body to Starlette; preserve disconnect semantics."""
    read = 0
    empty_sent = False
    rewound = False

    async def replay() -> Message:
        nonlocal read, empty_sent, rewound
        if not rewound:
            await run_in_threadpool(spool.seek, 0)
            rewound = True
        if read < length:
            piece = await run_in_threadpool(
                spool.read, min(CV_BODY_REPLAY_CHUNK_BYTES, length - read)
            )
            if not piece:
                raise CVRequestBodyMalformed("CV buffered body truncated.")
            read += len(piece)
            return {
                "type": "http.request",
                "body": piece,
                "more_body": read < length,
            }
        if not empty_sent and length == 0:
            empty_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return await receive()

    return replay


def open_private_cv_spool() -> tempfile.SpooledTemporaryFile[bytes]:
    """Private process-owned temporary storage, automatically closed by caller."""
    return tempfile.SpooledTemporaryFile(
        max_size=CV_BODY_SPOOL_MEMORY_BYTES,
        mode="w+b",
    )
