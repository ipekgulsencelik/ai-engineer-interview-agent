# Building an adaptive interview agent for AI Engineer roles

*Draft for a technical blog post. Numbers and file paths refer to this
repository.*

Most interview practice tools ask a fixed list of questions and show a model
answer. A real interviewer does three things they don't: probes where your CV
is thin, follows the job market, and changes difficulty as you answer. This
project is an attempt to build that interviewer for AI Engineer roles, and to
build it so the decisions can be inspected, measured and trusted.

## 1. Choosing the next question

Each question in the bank (72 questions, 8 areas × 3 levels) gets a priority:

```text
priority = 0.50 × market demand + 0.35 × CV gap + 0.15 × level fit
```

- **Market demand** is the share of recent job postings that ask for the
  area. A small pipeline ("JobIntel") reads postings, maps skills to the 8
  areas through a taxonomy, and writes a weights file with a trend per area.
- **CV gap** is 1 when the candidate's CV does not cover the area.
- **Level fit** prefers questions at the candidate's current level.

The formula is not the whole decision. Hard rules run first: never repeat a
question, stay at the current level, rotate categories so a high-demand area
cannot take over the interview. The formula only ranks what the rules allow.
And the UI shows the components ("asked because it is not covered by your CV
and asked for in 80% of recent postings"), because an interview that cannot
explain its questions is hard to trust.

## 2. The interview as a state machine

The interview runs on a LangGraph graph with four nodes:
`select_question → ask_candidate → evaluate_answer → update_level`, looping
until the question limit. `ask_candidate` calls `interrupt()`, so each HTTP
request resumes the graph with the candidate's answer, and SQLite checkpoints
make interviews survive restarts and browser refreshes.

Two details turned out to matter:

- **Grading is its own node.** LangGraph re-runs the interrupted node on
  resume. With grading inside `ask_candidate`, a retried request would grade,
  and pay the LLM for, the same answer twice.
- **State is serialized as explicit JSON.** The default checkpoint serializer
  silently broke the frozen, slotted domain dataclasses: tuples came back as
  lists and a nested evaluation came back as `None`, without an error. A
  small codec and a round-trip test fixed it, and the codec is versioned so
  old checkpoints keep loading as the session grows new fields.

## 3. Grading, and measuring the grader

Answers are graded on a rubric: technical accuracy 40%, depth 35%,
communication 25%. With a Groq key the LLM grades; without one, an offline
keyword evaluator does, so the app works with no API key at all.

An LLM grader is only useful if it agrees with humans, so Phase 2 is a
measurement, not a feature: 50 answers written at intended quality tiers,
including adversarial ones (confident nonsense, keyword stuffing,
off-topic). Three people grade them blind in a small annotation app that
never shows other scores and shuffles the order per annotator. The baseline
script then reports inter-rater agreement (quadratic-weighted kappa, Fleiss'
kappa), the human-LLM correlation with a confidence interval, and a
ready / not ready decision. Fine-tuning (Phase 3) is gated on that number:
without a baseline you cannot tell whether fine-tuning helped.

## 4. Turning one interview into practice over time

With sign-in, interviews belong to their owner, which makes three things
possible:

- **Progress**: per-area scores across interviews, with a trend.
- **Spaced repetition**: any question scored below 7/10 enters a review
  deck. It comes back after 1, 3 and then 7 days as long as you keep passing,
  resets to 1 day when you fail, and leaves the deck after three passes in a
  row. The server computes the due list from your own interviews; the client
  never sends question ids.
- **A report** at the end of each interview: a radar of your scores against
  market demand, a demand-weighted "market alignment" score (shown with how
  much of the market the interview covered, because 90% alignment on two
  questions means little), and a development plan ranked by
  `demand × score gap`, listing the key points your answers missed and the
  skills employers ask for in that area.

Nothing derived is stored. History, progress, reviews and reports are computed
on request from the interview checkpoints, so deleting an interview removes
it everywhere.

## 5. Talking instead of typing

Voice mode is an optional toggle, never a replacement: any failure (no
microphone, provider down, quota exhausted) leaves the text box working. The
question is read aloud (ElevenLabs, with offline piper as a fallback, cached
per question because bank questions are fixed). The answer is transcribed
(local faster-whisper, with Groq Whisper as a fallback) into the answer box,
where the candidate can correct it before submitting. Grading therefore has a
single path: voice produces text, text is graded.

Word timings make a second kind of feedback possible: pace (words per minute
between the first and last word), pauses, and filler words in English and
Turkish. Whisper tends to clean "um" and "uh" out of transcripts, so English
transcription uses a short prompt that itself contains fillers, a known way
to keep them. Delivery feedback never changes the score.

## 6. Treating candidate data as candidate data

CVs, answers and recordings are personal data, and several decisions follow
from that:

- Candidate-data routes authenticate before the request body is read, bound
  the body while streaming it, and have per-user and per-tenant quotas.
- Audio is transcribed in memory and discarded.
- In production, every route that is not owner-authorized interview access
  is denied by default, including routes added later.
- Docker Compose publishes ports on loopback only, because demo mode has no
  sign-in.
- The UI reaches the API over real loopback (the UI container shares the API
  container's network namespace), because the sign-in bridge refuses to send
  tokens over plaintext non-loopback HTTP, and that check should not be
  weakened for convenience.

## 7. What testing actually caught

About 3,750 tests run on every push, with ruff and pyright. The useful ones
were often not the obvious ones:

- **An import-health test** imports every module under `src/`. Its first run
  found 55 modules that no longer imported: moved files, renamed constants,
  circular imports and code that depended on classes that were never written.
  One of them was a page in the UI's navigation menu that crashed on click.
  35 were repaired, 13 dead copies were deleted, and the list is now empty
  and enforced.
- **Running the real thing** found what unit tests did not: the documented
  `streamlit run` command failed because the project is not installed into
  the virtual environment; the UI container could not import its own code;
  the README's sample `.env` used a setting name that crashed startup; and a
  benchmark dataset file was empty.
- **Windows** found a test that read UTF-8 reports with the platform default
  encoding. A guard test now requires every text read and write to name its
  encoding, so Linux CI catches the next one.

## What's next

- Run the Phase 2 annotation with three raters and publish the human-LLM
  agreement.
- Fine-tune a smaller grader only if the baseline shows room to improve.
- Deploy to Cloud Run. The image went from 8.8 GB to 2.3 GB by installing
  the CPU build of torch instead of PyPI's default, which ships CUDA
  libraries this CPU-only app never uses; `uv.lock` stays unchanged.

The code, the decisions and the documents behind each section are in this
repository; [architecture](../architecture.md) is the map.
