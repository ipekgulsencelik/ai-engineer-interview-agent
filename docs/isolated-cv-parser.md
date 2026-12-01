# Phase 4 — Isolated CV parsing, first increment

**Status: experimental adapter, NOT enabled in API dependency injection.**

The existing `PdfPlumberCVTextExtractor` still powers the CV pipeline.
`IsolatedCVTextExtractor` implements the same application port and starts a
separate Linux Python process. The child applies RLIMIT_CPU (8s soft / 9s
hard), RLIMIT_AS (768 MiB), RLIMIT_FSIZE (1 MiB) and disables core dumps
before importing pdfplumber. The parent applies a 12s wall-clock deadline,
kills the complete child process group on exit, and accepts only a bounded
JSON status/text result (max 20,000 extracted characters).

No PDF content, stack trace, or parser stderr is returned on error. Existing
page/geometry/character validation is reused inside the child.

## Explicit limits and release blockers

- **Not a full sandbox:** The child inherits the API account's OS privileges,
  network access, read permissions, and filesystem namespace. Do not use it
  for production untrusted uploads until container/OS-level no-network,
  read-only filesystem, seccomp, least privilege and file-descriptor policy
  have independent security acceptance.
- Child `RLIMIT_AS` is Linux-specific; Windows is deliberately unsupported.
- `subprocess.communicate` buffers stdout before the parent checks the
  output size. The executable is repository-controlled but a compromised
  worker could still cause memory pressure; migrate to bounded streaming IPC
  before enabling in production.
- Worker admission / request cancellation / process lifecycle integration
  is not yet wired into the FastAPI/Streamlit upload flows.
- Existing production deny-by-default remains unchanged.
- Issue #72 (ownership, retention and OIDC acceptance) and Issue #47
  (supply-chain release vulnerability gate) remain blockers.

## Checks

Run `uv run pytest -q tests/infrastructure/test_isolated_cv_text_extractor.py`,
`uv run ruff check .`, `uv run pyright`, and the complete CI suite.
Do not claim checks passed until the exact branch head CI reports success.
