# CV request and PDF resource budgets — Issue #72 (increment 2)

The authenticated candidate API identity boundary from merged PR #73
already blocks unverified requests before FastAPI parses multipart.
This increment hardens **authenticated CV uploads**, even with
`Transfer-Encoding: chunked` or omitted/deceptive Content-Length.

## Transport budget
- Maximum **6 MiB** complete HTTP CV multipart body, including framing.
- An initial Content-Length preflight still rejects declared oversize.
- The ASGI transport request stream is actually counted before any
  multipart parser, candidate extraction or LLM is reached.
- Private spooled temporary storage has a **1 MiB RAM threshold**,
  rolls over to an OS-owned temporary file; writes, replay reads, seek and
  file closure run via a worker thread, not the ASGI event loop. The buffer
  closes after the response, error or cancellation.
- At most 8,192 ASGI body message fragments; malformed or disconnected
  streams receive a fixed 400 response. Declared and actual lengths must
  match. No content or identity is recorded in logs or telemetry.
- The existing individual PDF file limit stays **5 MiB** after multipart
  parsing. The preflight does *not* authorize wider production API exposure.

## PDF extraction budget
- **Maximum 10 PDF pages**; reject longer CVs rather than silently
  truncating the document.
- **Maximum 20,000 extracted characters**; limit glyph count before
  text extraction to avoid excessively long prompt inputs.
- Reject oversized page geometries above 4,000,000 square PDF points.
- Preserve the already-merged stricter 20k text limit and HTTP 413 mapping
  rather than reintroducing the former 120k allowance.
- File remains process-private and is removed after extraction, including
  failure paths.

## Enterprise limitations and follow-ups
These **are not CPU or wall-clock execution quotas**. pdfminer/pdfplumber
may still consume significant resources while parsing malicious
compressed, encrypted, deeply nested or otherwise pathological PDFs.
Do not enable public CV upload in production until PDF processing
runs in an isolated worker with explicit CPU/memory/time quotas and
concurrency/rate controls, malware scanning and processor privacy
assessment. Use a trusted ingress with hard connection/body-time limits.
The existing production API route allowlist continues to deny CV upload.

The upload buffer is one per authorized in-flight CV request. Admission
control and per-user/tenant rate limiting are mandatory before enabling
real candidate traffic.

Do not consider Issue #47 supply-chain security complete because unit
tests or these transport limits pass.
