# Phase 4: production API exposure boundary

**Purpose:** Refuse to expose API endpoints without independently verified
per-user authorization when `ENV=prod` or `ENV=production`.

The authenticated session endpoints from Phase 4.1 are the ONLY application
operations permitted by this boundary, alongside the GET liveness endpoint.
Every other HTTP operation receives 404, including unauthenticated CV upload,
standalone answer grading, question retrieval, market data, dashboards,
unknown endpoints, FastAPI OpenAPI JSON and interactive documentation. This
is a **deny-by-default** gate: adding a new router never publishes it by
accident. The exact method and ASCII session-ID shape are reviewed centrally
in `src/api/security/production_exposure_boundary.py`.

Production allowlist:
- `GET /api/v1/health/`
- `POST /api/v1/interview/sessions` (still requires a signed identity)
- `GET /api/v1/interview/sessions/{session_id}` (owner-only)
- `POST /api/v1/interview/sessions/{session_id}/answers` (owner-only)
- `DELETE /api/v1/interview/sessions/{session_id}` **only when the Phase 4.2
  deletion PR is merged**; until then the underlying API still returns 405/404

The boundary does **not** authenticate sessions; the existing JWT and ownership
service enforce the authorization inside the explicitly exposed interview API.
No authentication token allows access to the excluded CV and grading routes.
This is intentional: those endpoints lack their own identity/tenant scoping,
storage isolation, deletion and audit contracts. The Streamlit UI may render
the market panel without backend data, and CV analysis is unavailable in
production until independent protection is merged.

The gate is ASGI middleware at the composition root, so ordinary HTTP routes
cannot bypass it via query params or newly registered routers. It does not
replace network restrictions, HTTPS termination, origin protection, rate
limiting, egress rules, CSRF controls or IdP session revocation. It rejects all websocket requests in production (code 1008) until
a separately authorized websocket route can be safely designed.

Both the middleware and the startup authentication guard use the same
`is_production_environment()` predicate, including case and surrounding
whitespace normalization. No production spelling can activate only one guard.

`ENV=development` retains the local demo behavior. The operator MUST set
`ENV=production` in any real deployment and `INTERVIEW_AUTH_ENABLED=true`.
A misconfigured environment bypasses this runtime gate, so production
deployment IaC/config validation and staging smoke tests must verify both.

**Production release remains blocked by Issue #47**, and interview deletion
still requires the pending Phase 4.2 PR #69. These tests are necessary but
not sufficient for public launch.
