# Phase 4.3 — candidate-data API identity guard (Issue #72, increment 1)

**This PR is an incremental identity boundary, NOT full candidate-data
authorization or enterprise production approval.**

## Scope

In authenticated mode, API requests to these route families require the same
signed and issuer/audience/expiry-validated API bearer as interview sessions:
`/api/v1/cv/*`, `/api/v1/evaluations/*`, and `/api/v1/retrieval/*`.
Untrusted X-User / X-Tenant headers are never identities. Legacy local demo
mode remains usable with auth disabled, subject to deployment restrictions.

Both an ASGI middleware and a FastAPI dependency perform the authorization.
The middleware executes **before** FastAPI's multipart/JSON parsing, temporary
PDF creation, answer evaluation, retrieval, or dependency service resolution.
The common `authenticate_candidate` helper is also used by owner-verified
interview sessions so JWT semantics cannot drift between endpoints.

The Streamlit backend mints a fresh short-lived first-party bearer per CV,
standalone evaluation, or retrieval request. Multipart POST has redirects
disabled so candidate PDFs and bearer tokens cannot be replayed to a 3xx
location. Raw bearer tokens are not stored in browser or URL session state.

## Data lifecycle

The current CV route reads at most 5 MiB, validates the PDF magic signature,
uses a private OS temporary file and deletes that file on normal return
and exceptions. Results are returned to the signed caller; **there is no
durable candidate CV result or per-user CV record yet**. The UI holds any
analysis in user-isolated Streamlit state and clears it on identity change.
Standalone evaluation/retrieval are request-scoped computations; no new
result persistence is introduced by this PR.

The early ASGI check rejects declared multipart lengths above 6 MiB, but an
absent or inaccurate Content-Length does not enforce a complete network
stream limit. Configure request-size, timeout and concurrency limits at
an authenticated ingress gateway before publicly enabling uploads. Sandbox
untrusted PDF parsing and constrain PDF page/text/CPU time for production.
LLM processors may receive CV content; obtain data processing agreements,
retention controls and consent/notice before real users are onboarded.

## Production containment still active

**PR #71's fail-closed production allowlist continues to return 404** for
CV, standalone evaluation and retrieval APIs, even for valid bearers.
These paths must not be added until object ownership, per-tenant isolation,
per-user rate limiting, policy-based authorization, processor privacy,
retention/deletion, and live IdP staging acceptance are independently
completed. Stacked branch targets PR #71; no production deployment.

## Validation

```bash
uv run ruff check .
uv run pyright
uv run pytest -q tests/api/test_candidate_identity_api.py
uv run pytest -q tests/api/test_candidate_body_gate.py
uv run pytest -q tests/ui/test_oidc_interview_api_integration.py
uv run pytest -q
```

**Remaining blockers:** Issue #47 strict dependency audit and container scans;
Issue #67 secure deletion/retention; Issue #72 full candidate resource
authorization; real OIDC and backup/incident/runbook validation.

## Stacked PR validation

This branch depends on PR #71's production containment behavior. The PR may
temporarily target `main` for the repository's existing required GitHub
Actions CI, which is configured for `pull_request` events against `main`
and `develop` only. This does not authorize merging the parent security
boundary or expanding the production allowlist.

## Reverse-proxy mounting

The early ASGI gate compares the *router-relative* path by accounting for
`scope["root_path"]` on complete path-segment boundaries. In particular, a
deployment mounted under `/interview` still blocks unauthenticated CV
requests **before the body is read**. Prefix-like names such as
`/interview-like` must not be stripped. Reverse-proxy acceptance tests
must exercise the exact forwarded root-path configuration.

## Redirect security

All authenticated JSON API requests (interview, standalone evaluation,
retrieval) and CV multipart uploads **disable HTTP redirects** while carrying
a signed bearer token. A 3xx response is rejected rather than attempting to
deliver credentials or candidate content to another origin. Public demo
requests without authentication preserve their previous redirect behavior.

## Operational acceptance checklist

- Confirm reverse-proxy `root_path` is injected by trusted infrastructure,
  not derived directly from user-controlled forwarded headers.
- Configure ingress upload body-size limits, connection timeouts, per-user
  request quotas, and PDF processing isolation before any production CV access.
- Verify real OIDC/Keycloak login and logout behavior in staging with two
  separate identities and two tenants, including expired session rejection.
- Treat pre-body signed-identity enforcement as a necessary first layer.
  It is **not** authorization to read another candidate's persistent records.
- Run the strict lockfile audit, image vulnerability scans and privacy
  retention/backup checks. Keep Issue #47 unresolved until all release gates
  independently pass.

## Parser output budgets (increment 2)

The pdfplumber adapter now **rejects** PDFs above 10 pages instead of
silently reading only the first 10. It also limits the combined extracted CV
text to **20,000 characters** (including inter-page separators), returning
HTTP 413 for both violations before any downstream skill extraction or
LLM prompt is assembled. The existing 5 MiB upload limit remains unchanged.

These are output and page limits, **not** a reliable defence against
adversarial PDF parsing CPU/memory exhaustion, decompression bombs or long
external LLM calls. Do not expose production CV handling before OS/container
process sandboxing with wall-clock/CPU/memory budgets and gateway quotas.
