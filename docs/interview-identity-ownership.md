# Phase 4 — Interview API identity and ownership boundary (increment 1)

This is a **first-party API security foundation**, not completed identity
onboarding or public production readiness. The Streamlit demo UI still uses
the intentionally unauthenticated local mode; an end-to-end per-user login
experience is **not** included.

## Security modes

- `INTERVIEW_AUTH_ENABLED=false` is allowed **only** for local development
  (the legacy demo and tests). **Do not expose this mode to external users.**
- If `ENV=production` or `ENV=prod`, `ServiceContainer` raises at
  startup unless `INTERVIEW_AUTH_ENABLED=true`.
- When enabled, all three interview session API routes require
  `Authorization: Bearer <signed-token>`. A missing, invalid or expired token
  returns HTTP 401 with `WWW-Authenticate: Bearer`.
- The API verifies pinned `HS256` JWT signatures, strict `iss` and `aud`,
  `iat`/`nbf`/`exp`, maximum one-hour token lifetime, and nonempty
  `sub` and `tid`. Shared HMAC secrets must be at least 32 bytes.
  The issuer must be **trusted** and control the signing key. **Never** trust
  user-provided headers or JSON claiming a subject/tenant.
- `INTERVIEW_AUTH_HMAC_KEY` is a secret-manager/environment secret (not
  committed to source). Configure issuer/audience with
  `INTERVIEW_AUTH_ISSUER` and `INTERVIEW_AUTH_AUDIENCE`.
  **The interview API does not issue credentials or implement account login.**
  OIDC/JWKS verification, key rotation, MFA, session logout and identity
  provider integration are separate work. Do not enable this mode with a
  shared, untrusted, browser-visible signing key.

## Ownership lifecycle

The authenticated principal is the tuple
`(issuer, tenant_id, subject_id)`. A separate file-backed SQLite store maps
`session_id` to one principal. Before creating a LangGraph checkpoint, the
application **atomically reserves ownership** with `INSERT OR IGNORE`.
Subsequent requests verify the **exact owner** before reading checkpoints,
retrieving answers, evaluating responses, or recovering interrupted work.

- The first owner wins; no overwrite or reassignment operation is exposed.
- A different user, tenant, unknown session or missing legacy mapping
  receives the **same HTTP 404**. Resource existence is not disclosed.
- Authentication runs before session ownership lookup. No guessing a random
  session ID can bypass the identity check.
- Ownership survives process restarts, because SQLite is file-backed.
- If ownership persistence fails, the API fails closed. On a graph-creation
  failure a reserved but empty ownership row may remain; retention and
  orphan cleanup will be implemented separately.
- The ownership store is separate from LangGraph's checkpoint SQLite file,
  so there is no distributed transaction or full multi-worker checkpoint
  coordination. One-process locking is not enough for multi-replica
  production deployment.

The ownership file defaults to `data/app/interview-owners.sqlite` (WAL);
keep it and `data/app/interviews.sqlite` on the same private storage,
filesystem permissions, backup, recovery and encryption policies.

## Clean Architecture

- Domain/application: `VerifiedInterviewPrincipal`,
  `InterviewOwnershipPort`, `InterviewOwnershipService`.
- Infrastructure: `HMACInterviewTokenVerifier`,
  `SQLiteInterviewOwnershipRepository`.
- API adapter: `get_interview_access` validates the bearer token, then
  injects an owner-aware access context into start, read and answer routes.
- Configuration/composition: `ServiceContainer` creates both adapters
  from centrally managed settings with test overrides.

The existing LangGraph orchestration and session domain model are unchanged;
authorization is enforced at the **API boundary**. Direct internal calls to
`InterviewGraphRunner` do not acquire access control automatically. Do not
expose that lower-level service to untrusted callers.

## Threat and rollout limitations

- No actual identity provider is integrated yet. Users must receive
  verified short-lived credentials from a separate trusted issuer.
- Streamlit currently has no per-user bearer login: secure API mode is meant
  for integration tests and future authenticated frontend work. **Do not
  substitute one global UI service token for individual user identities.**
- Other API endpoints (e.g. CV upload and evaluation) are outside this PR's
  scope. Real candidates must not be onboarded before those routes and
  downstream storage have their own access and retention policies.
- No rate limiting, user deletion, retention expiry, access revocation,
  regulatory compliance attestation, audit immutability, encryption-at-rest
  management, cross-worker checkpoint leases or exactly-once LLM billing
  guarantee is claimed.
- Existing checkpointed sessions created in unauthenticated mode have no
  ownership record and are **intentionally inaccessible** through the new
  secure mode. Data migration must require a verified migration procedure.
- Do not consider the normal CI's release *contract tests* a substitute for
  the image and dependency vulnerability gates in Issue #47.

## Tests

```bash
uv run ruff check .
uv run pyright
uv run pytest -q tests/api/test_interview_ownership_api.py
uv run pytest -q
```

Test the authenticated API mode with unique test-only HMAC keys in CI and
never log bearer tokens or store them in GitHub repository secrets meant
for publicly triggered pull-request jobs.
