# Phase 4 — Candidate workload admission (Issue #72, increment 3)

This increment implements **cross-process admission quotas** for the
currently ephemeral CV, standalone evaluation, and question-retrieval APIs.
It is not a persisted candidate-data ownership model, a worker sandbox or
authorization to enable candidate endpoints in production.

## Placement and trust

The request enters these ASGI middleware layers in this order:

1. `ProductionExposureBoundaryMiddleware` **denies** CV/evaluation/retrieval
   in production (unchanged).
2. `CandidateAdmissionMiddleware` can enforce quotas before reading any
   request bytes, using a **verified API bearer**. It is opt-in for staging.
3. `CandidateDataAuthenticationMiddleware` checks authentication again and
   validates CV multipart length and actual bytes before parsing.
4. Route dependencies verify identity again before service execution.

Quota keys are SHA-256 hashes of canonical tuples
`(issuer, tenant_id, subject_id)` and `(issuer, tenant_id)`; neither JWTs,
CV content nor raw subject/tenant strings are stored. The issuer is included
to avoid collisions between providers. **These are pseudonymous keys, not
cryptographically anonymized identities.** Keep the database private and
delete it according to the applicable retention policy.

Enable in a trusted development or isolated staging deployment with
`INTERVIEW_AUTH_ENABLED=true`, a verified issuer and:

```text
CANDIDATE_ADMISSION_ENABLED=true
CANDIDATE_ADMISSION_DB_PATH=data/app/candidate-admission.sqlite
```

The file must be on shared **POSIX-lock-compatible** storage if multiple
processes are to coordinate; individual container-local SQLite files do
**not** implement cluster-wide quotas. Use PostgreSQL/Redis or another
supported transactional lease store before distributed cloud deployment.

## Default budgets

| Workload | Per user concurrent | Per tenant concurrent | Per user/hour | Per tenant/hour |
|---|---:|---:|---:|---:|
| CV analysis | 2 | 8 | 8 | 40 |
| Standalone evaluation | 3 | 12 | 60 | 300 |
| Question retrieval | 5 | 20 | 180 | 800 |

The application policies are explicit, validated, injectable for tests.
At admission, one SQLite `BEGIN IMMEDIATE` transaction checks both
per-user and per-tenant active leases and rolling-window counters, then
writes the attempt and lease together. A rejected request returns **429**
with `Retry-After`; it never enters body parsing or calls an LLM. If the
admission store fails, return **503** instead of proceeding without limits.

Leases are removed in a `finally` block on success or failure. Hard process
termination is recovered after **600 seconds** by lease expiry; this is a
safety backstop, **not a strict wall-time execution cap or a renewal
protocol**. Operations longer than the TTL can overlap with new admissions.
A dedicated isolated worker with actual hard deadlines is required before
expanding public access. Worker clock skew, SQLite capacity and global
admission availability need operational testing and monitoring.

The rolling counters record admitted requests for one hour after the event;
releasing a lease does **not** refund a rate admission. Admission is
fail-closed on missing verified identity and storage outages when enabled.
When disabled locally, legacy demo and tests run without quota changes.

## Explicitly out of scope

- Authenticated `/api/v1/cv/analyze` and `/api/v1/evaluations` currently
  return ephemeral results, without persisted per-user CV/result records.
  No such records or ownership control are invented in this PR.
- Full candidate-data retention/erasure (Issue #67), a sandboxed and
  deadline-limited PDF worker, malware scanning, HTTP connection limits,
  admission queue fairness, admin policies, key rotation, and direct
  OIDC/JWKS provider verification remain unfinished.
- This is not a DDoS defense; configure ingress, IP/network-level limits,
  request timeouts and concurrency controls upstream.
- **Production still denies all candidate CV/evaluation/retrieval routes.**
  This is intentionally not a production launch approval. Issue #47 is
  still a separate release blocker.

## Verification

```bash
uv run ruff check .
uv run pyright
uv run pytest -q tests/api/test_candidate_admission_limits.py
uv run pytest -q
```
