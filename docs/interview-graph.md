# Interview state machine (LangGraph)

Every interview, in the API and in `run_interview_graph`, runs on this graph
(`src/application/graph/interview_graph.py`):

```mermaid
flowchart TD
    start([START]) --> select_question
    select_question --> ask_candidate
    ask_candidate -- "interrupt: wait for the answer" --> evaluate_answer
    evaluate_answer --> update_level
    update_level -- "not finished" --> select_question
    update_level -- "max questions reached" --> finish([END])
```

| Node | Does | Service call |
|---|---|---|
| `select_question` | picks the next question: rules (no repeats, current level, category rotation), then the decision-8 formula | `next_question` |
| `ask_candidate` | pauses the graph with `interrupt` until the answer arrives | – |
| `evaluate_answer` | grades the answer (Groq rubric or offline evaluator) | `evaluate_answer` |
| `update_level` | records the turn and applies the level rule (average of the last 3 scores ≥ 8 up, ≤ 4 down) | `record_answer` |

Generate the diagram from the code with
`uv run python -m src.scripts.run_interview_graph --draw`.

## How a request maps onto the graph

| API | Graph |
|---|---|
| `POST /api/v1/interview/sessions` | new thread (`thread_id` = session id), runs until `ask_candidate` interrupts |
| `POST …/sessions/{id}/answers` | `Command(resume=answer)` on that thread, runs until the next interrupt or `END` |
| `GET …/sessions/{id}` | reads the thread's checkpointed state |

## Design decisions

- **Nodes are thin.** The rules live in `InterviewSessionService`; nodes call one
  method each. The graph owns the flow; the service owns the behaviour, and is
  tested on its own.
- **Grading is a separate node.** On resume LangGraph re-runs the node that
  interrupted. If grading lived in `ask_candidate`, a resumed or retried request
  could grade (and pay for) the same answer twice.
- **State is JSON.** LangGraph's default checkpoint serializer does not
  round-trip the frozen, slotted domain dataclasses: tuples become lists and the
  nested evaluation result comes back as `None`, without an error.
  `session_codec.py` converts sessions explicitly; a test checks the round trip.
- **Checkpointer.** SQLite by default (`INTERVIEW_DB_PATH`, default
  `data/app/interviews.sqlite`, WAL mode, git-ignored): interviews survive API
  restarts. The UI keeps the interview id in the URL (`?interview=<id>`), so a
  browser refresh resumes at the same question via `GET /sessions/{id}`
  (`current_question`). An empty `INTERVIEW_DB_PATH` keeps interviews in memory
  (bounded to 1000, oldest evicted), as the tests do.
- **Data.** The database holds candidate answers, which are personal data, and
  every graph step is a checkpoint (about 170 KB per 4-answer interview).
  Retention/deletion arrives with user accounts; until then, delete the file
  to erase all interviews.
- **Access.** In local demo mode (`INTERVIEW_AUTH_ENABLED=false`), the
  interview id remains the only access key; do not share the link or expose
  that mode to external users. With verified bearer auth enabled, the
  identity's issuer, tenant and subject are atomically bound to each session
  before the first graph checkpoint. Both resume and answer endpoints deny
  access to all other identities. Production refuses auth-disabled startup.
  See `docs/interview-identity-ownership.md` for the limitations: signed
  token issuance, real OIDC login and frontend auth are not yet integrated.

- **Crash recovery.** If a stored checkpoint stops in `evaluate_answer`,
  `update_level`, or `select_question` after a submitted answer, the
  runner resumes from that persisted state on session lookup or answer retry.
  A retry does **not** replace the previously checkpointed answer. Session
  operations are serialized per interview **within one API worker** using
  bounded striped locks; a multi-worker deployment still needs distributed
  locking/leases and request idempotency.
- **Exactly-once caveat.** An external LLM call completed just before a crash
  may run a second time if its result was not yet checkpointed. A durable
  evaluation idempotency ledger is still needed to guarantee that paid
  inference is never repeated.
- **Browser outages.** The Streamlit page retains the URL's interview id
  and offers retry for connection failures or non-404 API errors. Only a
  confirmed 404 clears the invalid id.
