# Phase 4 — Isolated CV parsing, experimental increment

**Status: experimental and explicitly opt-in for development/test; disabled by default. No production approval.**

By default the existing `PdfPlumberCVTextExtractor` still powers the CV
pipeline. Set `CV_PARSER_BACKEND=isolated_experimental` only for explicit
Linux development/test experiments. `IsolatedCVTextExtractor` is an
alternative infrastructure implementation of the existing application port. It starts a separate Linux
Python process, invokes the same bounded pdfplumber extraction routine, and
communicates with JSON over stdout.

## Implemented controls

- The child applies `RLIMIT_CPU` (8s soft / 9s hard), `RLIMIT_AS` (768 MiB),
  `RLIMIT_FSIZE` (1 MiB) and zero core dump limit before importing the parser.
- Parent extraction has a default 12s wall-clock budget (configurable up to 60s).
- Stdout is consumed through a nonblocking selector in 8 KiB blocks and
  never retained above 128 KiB (limit + 1 byte for overflow detection).
  Oversized, malformed or unknown JSON messages fail closed. Replies are
  encoded explicitly as UTF-8 with Unicode-preserving JSON, so valid
  supplementary-plane characters are not expanded into escaped surrogate pairs.
  Protocol tests cover 12,000 supplementary Unicode codepoints, while a
  separate real-PDF regression covers non-ASCII Latin text.
- An optional application-owned `threading.Event` provides cooperative
  cancellation polling during reads. Cancellation causes process-group
  termination and direct-child reaping. A pre-set event prevents spawn.
- On timeouts, errors and successful replies the parent signals SIGKILL to
  the private process group before waiting for its direct child.
- Parser stderr is discarded; stack traces and uploaded CV content are not
  included in external error messages.
- The existing 10-page, 20,000-character, page geometry and glyph-count
  safeguards are preserved in the worker.

## Explicit limitations — no production enablement

1. **Not an OS sandbox.** The worker inherits the service account's read
   privileges, network and filesystem namespace. Container/OS-level
   no-network, read-only filesystem, no-new-privileges, syscall filtering,
   input-file-only mounts, runtime accounting and image hardening are pending.
2. **HTTP integration is experimental.** The selected extractor is wired
   through `ServiceContainer` and `CVContainer` when explicitly opted in;
   the app rejects experimental selection outside development/test, and
   rejects it on non-Linux hosts. No independent API cancellation event is
   passed to the worker yet. Authenticated pre-body limits, admission leases
   and production deny-by-default remain unchanged. Cancellation must not
   release an admission lease before the real worker exits.
3. **No durable resource ownership.** Candidate-specific CV/analysis
   authorization, storage ownership, erasure, backup retention and real
   Keycloak/OIDC staging acceptance remain Issue #72 requirements.
4. The child is Linux-specific. Windows development must use the existing
   local extractor; production fail-closed configuration must be separately
   reviewed. Child process creation itself is not covered by the wall-clock
   deadline, and external parent termination can leave an unowned subprocess
   until OS cleanup. Direct-child reaping is guaranteed only while the parent
   remains alive and the OS responds to kill/wait.
5. The stdout protocol is bounded, but this cannot constrain memory use of
   pdfplumber itself beyond the kernel resource budget. The application
   still receives extracted PII as plaintext after parsing.
6. **Release blocker #47 remains open.** Do not broaden the production route
   allowlist, publish the release image, or claim regulatory compliance.

## Developer opt-in (Linux only)

The default remains `CV_PARSER_BACKEND=local` on all systems. For **only
synthetic/test CV data** in local Linux development, use:

```bash
CV_PARSER_BACKEND=isolated_experimental uv run pytest -q tests/infrastructure/test_experimental_cv_parser_composition.py
```

For Windows development leave this setting at `local`; never silently fall
back from an explicitly requested isolated worker. The experimental flag is
rejected in `staging`, `prod` and `production` environments. This is **not**
a supported deployment configuration for real candidate documents.

## Verification

```bash
uv run pytest -q tests/infrastructure/test_isolated_cv_text_extractor.py
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q
```

The above commands are required gates, not claims of execution. Confirm the
checks against the exact PR head in GitHub Actions. Perform an independent
security review before further integration.
