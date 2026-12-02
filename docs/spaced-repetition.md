# Spaced repetition (Phase 4)

> "Two weeks ago you scored 4/10 on this question. Let's try it again."

The interview remembers which questions a signed-in user found hard and asks
them again at growing intervals. This turns the one-off interview simulator
into a longitudinal coach, next to the history and progress views
(`GET /interview/sessions`, `GET /interview/progress`).

## Schedule

A Leitner-style schedule over every question the user has answered
(`src/application/services/spaced_repetition.py`):

| Rule | Value |
| --- | --- |
| Enters the review deck | first attempt below **7/10** (`PASS_SCORE`) |
| Next review after an attempt | `INTERVAL_DAYS[streak]` = **1, 3, 7** days |
| `streak` | consecutive passing attempts (≥ 7) at the end of the history |
| A failed review | resets the streak, so the question is due the next day |
| Leaves the deck | after **3** consecutive passes (`GRADUATION_STREAK`) |

Questions that never scored below 7 are not scheduled. Due items are ordered
by lowest last score, then by how long they have been due.

The schedule reads up to the owner's newest **500** interviews (the ownership
repository maximum, `REVIEW_SESSION_LIMIT`), independent of the 100-interview
history display limit. A question whose every attempt is older than that
window drops out of the deck. Keeping review state in its own table would
remove this bound; it is not needed at the current scale.

The time of an attempt is the start time of its interview: the ownership
record's `created_at`, with one-second resolution. Interviews started in the
same second are ordered by insertion.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/interview/reviews` | `due`, `upcoming`, `graduated`, `next_due_at`, with the last score and the number of attempts per question |
| `POST /api/v1/interview/sessions` with `"review_due": true` | starts an interview with the due questions first (at most `max_questions`), then continues adaptively |

- **The client never sends question ids.** The server computes the due list
  from the caller's own interviews, so a client can neither choose arbitrary
  questions nor read another user's schedule. If nothing is due, the start
  call returns `409`.
- **Review questions bypass the level and category rules.** The point is to
  ask the exact question again. They are marked with `"review": true`, and
  they carry no `selection` explanation, because the priority formula did not
  choose them.
- **Sign-in is required.** Both endpoints follow the same owner scoping as
  history: `401` without a valid token, and `404` in the unauthenticated demo
  mode. `GET /interview/reviews` is on the production exposure allowlist as an
  exact `GET` path.
- **Old checkpoints still load.** The session keeps the scheduled ids in
  `InterviewSession.review_question_ids`, which the checkpoint codec
  persists. Checkpoints written before this feature load with no reviews.

## UI

The **My Progress** page has a *Spaced repetition* section:

- the due questions, with the last score and how long ago it was;
- a "Review N due questions" button, which starts a review interview;
- when nothing is due, the time of the next review;
- the number of mastered questions.

In the interview, a review question carries a 🔁 note in place of the
"why this question" line.
