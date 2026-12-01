# Accounts and access control

Interviews and CV analyses belong to user accounts. Authentication is enforced
by the API, not only by the UI, so calling the API directly cannot bypass it.

## Endpoints (`/api/v1/auth`)

| Method | Path | |
|---|---|---|
| POST | `/register` | `{username, password}` → 201, bearer token |
| POST | `/login` | `{username, password}` → bearer token; 401 wrong credentials, 429 locked |
| POST | `/logout` | revokes the token used |
| GET | `/me` | the signed-in user |
| DELETE | `/me` | deletes the account **and every interview with all answers** |

Protected: `POST/GET /interview/sessions…` and `POST /cv/analyze` require
`Authorization: Bearer <token>`. Public: `/health`, `/market`.

## How it works

- **Passwords:** scrypt (stdlib, memory-hard; n=2^14, r=8, p=1, 16-byte salt),
  parameters stored with each hash. 10–128 characters.
- **Tokens:** 256 random bits, returned once. The database stores only their
  SHA-256, so a leaked database contains no usable tokens. Tokens expire after
  7 days; logout revokes one token, other devices stay signed in.
- **Brute force:** 5 failed logins within 15 minutes lock that username until
  the window passes (429).
- **No user enumeration:** wrong password and unknown user return the same
  error, and an unknown user costs the same hashing time.
- **Ownership:** every interview is bound to the user who started it. Someone
  else's interview id returns **404**, the same as a non-existent id, so ids
  cannot be probed.
- **Deletion:** `DELETE /me` erases the user's interview checkpoints, then the
  user; tokens and ownership rows cascade.

Storage: `APP_DB_PATH` (default `data/app/app.sqlite`, git-ignored), separate
from the interview checkpoints (`INTERVIEW_DB_PATH`).

## UI

The Streamlit app shows only the sign-in / create-account screen until the
user signs in. The token is kept in that browser session's `st.session_state`,
never in shared server state, so concurrent users of one Streamlit server
cannot see each other's tokens. A refresh asks the user to sign in again; an
interview link (`?interview=<id>`) resumes after sign-in. An expired or revoked
token sends the user back to the sign-in screen. The sidebar offers sign-out
and account deletion (confirmed by typing the username).

## Not included yet

E-mail verification, password reset, OAuth sign-in, and persistent sign-in
across refreshes (would need a secure cookie). Before a public deployment
(Faz 7), serve the API over HTTPS only.
