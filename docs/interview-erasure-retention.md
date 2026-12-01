# Phase 4.2 — interview erasure and bounded retention (increment 1)

**Not production-ready.** Issue #47 remains a hard release blocker. This is
a coarse-grained, single-node SQLite deployment increment. It does not cover
CV uploads, other API resources, OIDC browser login, key rotation, or
replicated deployments.

## Owner-initiated deletion

Authenticated `DELETE /api/v1/interview/sessions/{session_id}` uses the
same signed credentials as GET and POST. A matching active owner receives
204; missing/other-owner/other-tenant/already-deleting/erased receives the
same non-enumerating 404, and missing/invalid credentials receive 401.
Deletion is unavailable to the unauthenticated demo (404).

An atomic state change active -> deleting **precedes** any checkpoint
erasure. GET and POST deny every deleting session. LangGraph
`BaseCheckpointSaver.delete_thread()` erases the checkpoint history,
optional blob records and writes when supported by the installed saver; on success, the owner identity row is removed and a
non-PII session-ID tombstone prevents future rebinding. If deleting
checkpoints fails, a recoverable deleting marker remains, access is denied,
and DELETE reports 503. Operators must retry through the sweep command.

## Coordination and performance

All authenticated interview start/read/answer/delete operations hold a
shared, exclusive SQLite operation gate across the owner check and the
LangGraph operation. This serializes **all** secure interview requests,
including long LLM grading calls. It is a deliberate throughput limitation
to avoid deleting a thread while another process is writing it.
Timeouts or lock failure cause an error rather than allowing access.
Only cooperative API processes using the **same underlying filesystem and
ownership DB path** are protected. Direct LangGraph access, remote replicas,
or different DB paths break this guarantee. Do not publicly deploy.

## Retention

`INTERVIEW_RETENTION_DAYS=30` controls age from initial session
creation; retention does **not** mean the app deletes automatically.
Run an operator-controlled scheduled task at least daily, e.g.:

```bash
INTERVIEW_AUTH_ENABLED=true INTERVIEW_AUTH_HMAC_KEY=<secret> \
  uv run python -m src.infrastructure.operations.interview_retention_cli
```

The command marks up to 100 expired active sessions as deleting,
then retries up to 100 pending erasures. Failed sessions remain deny-all and
are deprioritized using a durable retry count so healthy sessions can progress
across batches. The CLI prints marked, erased and failed counts; a nonzero exit
code signals any failed erasure so operators can alert and investigate. Re-run
batches until the backlog is drained. The cutoff is calculated from UTC epoch seconds; the repository
supports a test clock. Legacy ownership rows acquire a retention baseline
at migration instead of being immediately purged.

## Limitations / data handling

- Checkpointer deletion clears live SQLite logical records. It does **not**
  promise cryptographic secure erasure of SQLite freelists, WAL pages,
  filesystem snapshots, historic backups, analytics exports or third-party
  LLM provider data. Define backup TTL, WAL checkpoints, media encryption
  and processor deletion contracts separately.
- A deleted session retains only an opaque random session-ID tombstone,
  not the owner's subject or tenant.
- SQLite ownership and checkpointer databases are distinct; tombstone-first
  behavior allows crash recovery but is not a distributed transaction.
- Erasure of other candidate resources is not implemented. No claims of
  GDPR/KVKK compliance or enterprise-wide right-to-erasure are made.
- An operator must run the retention sweep; a monitoring alert on unprocessed
  erasures and a bounded backlog are still required before production.
- Validate both isolated API concurrency and shared-filesystem deployments
  independently. This design is not a high-throughput multi-worker lease.

## Verification

```bash
uv run ruff check .
uv run pyright
uv run pytest -q tests/api/test_interview_deletion_api.py
uv run pytest -q tests/infrastructure/persistence/test_interview_erasure_retention.py
uv run pytest -q
```
