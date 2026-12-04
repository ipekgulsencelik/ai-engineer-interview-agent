# Architecture

How the parts of the AI Engineer Interview Agent fit together. Each feature
has its own document (listed at the end); this page is the map.

## Layers

```mermaid
flowchart LR
    ui["Streamlit UI<br/>src/ui"] -->|HTTP, bearer when signed in| api["FastAPI<br/>src/api"]
    api --> app["Application<br/>services, LangGraph graph, ports<br/>src/application"]
    app --> domain["Domain<br/>entities, scoring, rules<br/>src/domain"]
    infra["Infrastructure<br/>Groq, Chroma, SQLite, speech, market data<br/>src/infrastructure"] -.implements ports.-> app
    container["ServiceContainer<br/>composition root"] --> api
    container --> infra
```

- **Domain** has no I/O: questions, scoring (`QuestionPriorityScorer`), level
  transitions, evaluation results, validators.
- **Application** holds the use cases (`InterviewSessionService`, CV analysis,
  progress, spaced repetition, report, voice) and the **ports** they need:
  question repository, evaluator, LLM client, embeddings, speech.
- **Infrastructure** implements those ports: Groq LLM and Whisper, Chroma
  vector store, sentence-transformers embeddings, SQLite checkpoints and
  ownership, JSON question bank, JobIntel market data, faster-whisper,
  ElevenLabs and piper.
- **`ServiceContainer`** (`src/infrastructure/containers/service_container.py`)
  wires everything from settings, loads heavy parts lazily (embedding model,
  speech models) and accepts test doubles for every external dependency.
- **API** maps HTTP to use cases; security middleware runs before any body is
  parsed. **UI** talks to the API only, never to the services directly
  (except the Benchmark Dashboard, a local developer tool).

## An interview, end to end

```mermaid
sequenceDiagram
    participant U as UI
    participant A as API
    participant G as LangGraph (interview_graph)
    participant S as InterviewSessionService
    participant E as Evaluator (Groq or offline)
    participant C as SQLite checkpoints
    U->>A: POST /interview/sessions (level, CV skills, focus)
    A->>G: start thread (thread_id = session id)
    G->>S: next_question (rules + priority formula)
    G-->>C: checkpoint, interrupt at ask_candidate
    A-->>U: first question + why it was chosen
    U->>A: POST /interview/sessions/{id}/answers
    A->>G: Command(resume=answer)
    G->>E: evaluate_answer (rubric 40/35/25)
    G->>S: record_answer (level rule)
    G-->>C: checkpoint, interrupt or END
    A-->>U: score, feedback, next question
    U->>A: GET /interview/sessions/{id}/report
    A-->>U: radar data, market alignment, development plan
```

Question selection applies hard rules first (no repeats, current level,
category rotation, scheduled reviews first), then ranks by
`0.50 × market + 0.35 × CV gap + 0.15 × level fit`
([question-selection](question-selection.md)). The graph and its design
decisions: [interview-graph](interview-graph.md).

## Data

| Store | What | Where |
| --- | --- | --- |
| Question bank | 72 questions, 8 categories × 3 levels | `data/question_bank/questions.json` |
| Retrieval index | question embeddings for semantic search | Chroma, `data/chroma` (`index_question_bank`) |
| Interview checkpoints | every graph step, i.e. candidate answers | SQLite `data/app/interviews.sqlite`, or PostgreSQL with `INTERVIEW_DATABASE_URL` |
| Ownership | session → (issuer, tenant, subject), deletion state | SQLite `data/app/interview-owners.sqlite`, or PostgreSQL |
| Market data | job postings → demand per category, trend | `data/market_data` (`run_job_intel`) |
| Phase 2 dataset | 50 graded samples, blind annotations | `data/evaluation/phase2` |
| Voice cache | synthesized bank questions (no candidate data) | `data/app/voice-cache` |

History, progress, spaced repetition and the report are **computed on
request** from the owner's checkpoints; nothing derived is stored.

## Security model

- **Demo mode** (`INTERVIEW_AUTH_ENABLED=false`): no sign-in; the interview id
  is the only key, ports bind to loopback, history and reviews are not
  offered.
- **Signed in**: Streamlit OIDC (`st.login`) → short-lived HMAC JWT for the
  API ([interview-streamlit-oidc-bridge](interview-streamlit-oidc-bridge.md)).
  Every interview is bound to its owner before the first checkpoint; another
  owner gets `404` ([interview-identity-ownership](interview-identity-ownership.md)).
- **Candidate data routes** (CV, evaluations, retrieval, voice) authenticate
  before the body is read, have bounded bodies and admission quotas
  ([candidate-api-identity-boundary](candidate-api-identity-boundary.md),
  [candidate-admission-limits](candidate-admission-limits.md)).
- **Production** (`ENV=production`) denies every route that is not
  owner-authorized interview access, including unknown future routes
  ([production-api-exposure](production-api-exposure.md)).

## Quality gates

- `tests/import_health`: every module under `src/` imports (optional packages
  such as `mlflow` excepted).
- Contract tests for `.env.example`, Docker, compose, CI, release policy and
  PostgreSQL/observability references (`tests/ops`).
- CI: ruff, pyright, pytest, plus PostgreSQL, observability and release
  security jobs on every push.

## Feature documents

| Area | Documents |
| --- | --- |
| Interview | [question-selection](question-selection.md), [interview-graph](interview-graph.md), [interview-report](interview-report.md), [spaced-repetition](spaced-repetition.md), [voice-interview](voice-interview.md), [jobintel](jobintel.md) |
| Evaluation | [evaluation](evaluation.md), [phase2-annotation](phase2-annotation.md) |
| Security | [interview-identity-ownership](interview-identity-ownership.md), [interview-streamlit-oidc-bridge](interview-streamlit-oidc-bridge.md), [production-api-exposure](production-api-exposure.md), [candidate-admission-limits](candidate-admission-limits.md), [interview-erasure-retention](interview-erasure-retention.md) |
| Operations | [deployment](deployment.md), [development-guide](development-guide.md), [enterprise-release-readiness](enterprise-release-readiness.md), [observability-collector-slo-deployment](observability-collector-slo-deployment.md) |
