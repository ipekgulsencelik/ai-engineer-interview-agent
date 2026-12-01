# Phase 4 — Streamlit OIDC session → trusted interview API bridge

This PR connects Streamlit's **native OIDC login** to the existing
first-party, owner-bound interview API (#66/#68) through a **server-only
backend-for-frontend (BFF) credential bridge**.

**It does not make the whole product publicly deployable.** It does not
implement API-side OIDC JWKS verification or per-user auth for the CV upload,
evaluation, retrieval, market or dashboard APIs. These routes must be
separately protected before candidates are onboarded.

## Architecture

1. Streamlit uses its built-in `st.login()` OIDC authorization-code flow.
   Provider configuration lives in server-side `.streamlit/secrets.toml`
   or the deployment's secure secrets management system.
2. `st.user` exposes claims from the identity verified by Streamlit.
   The UI validates exact OIDC issuer/client audience and
   `iat`/`nbf`/`exp` on each request because Streamlit does not
   automatically expire stored login cookies on original ID-token expiry.
3. `OIDCInterviewBearerBridge` maps the user to a short-lived (at most
   60 seconds) **first-party API JWT** signed by the *trusted Streamlit
   server* using the same private HMAC key configured on the API.
   The API's existing HS256 verifier and SQLite owner mapping enforce
   access to its interview endpoints.
4. The UI does not expose the HMAC secret or minted API token to browser
   state or query params, and does not cache bearer tokens; each interview
   API request receives a fresh `Authorization: Bearer ...` header.
5. The tenant ID is selected by **trusted deployment configuration**,
   not user-controlled OIDC claims. Different OIDC subjects cannot read or
   write each other's stored interviews.
6. When a user logs out or switches identity, Streamlit clears cached
   interview progress, CV analysis and the old resume link.

This assumes the Streamlit *server* is an equally trusted component of the
authentication system. **Do not install untrusted Streamlit extensions or
run user-supplied Python code there.** The API key must remain only on the
trusted Streamlit and API servers (never browser JavaScript or the repo).
For stronger multi-service isolation, replace this HMAC bridge with
direct API-side asymmetric OIDC/JWKS validation and authorization.

## Deployment configuration

Enable matching API/UI settings (from environment or a secret manager):

```text
ENV=production
INTERVIEW_AUTH_ENABLED=true
INTERVIEW_AUTH_HMAC_KEY=<same long random server-only secret on UI and API>
INTERVIEW_AUTH_ISSUER=interview-agent-local
INTERVIEW_AUTH_AUDIENCE=interview-api

# UI server only: exact trusted OIDC claims/config
INTERVIEW_UI_OIDC_ISSUER=https://identity.example.org/realms/interviews
INTERVIEW_UI_OIDC_CLIENT_ID=streamlit-interview-client
INTERVIEW_UI_TENANT_ID=tenant-a
INTERVIEW_API_URL=https://interview-api.example.org
```

For illustration, Streamlit native OIDC secrets should look like:

```toml
# .streamlit/secrets.toml -- NEVER commit the real file
[auth]
redirect_uri = "https://interviews.example.org/oauth2callback"
cookie_secret = "<unique long random cookie secret>"
client_id = "<OIDC client id>"
client_secret = "<OIDC client secret>"
server_metadata_url = "https://identity.example.org/realms/interviews/.well-known/openid-configuration"
```

Configure the matching redirect URI in the identity provider. The
`INTERVIEW_UI_OIDC_CLIENT_ID` must equal the configured OIDC client ID;
`INTERVIEW_UI_OIDC_ISSUER` must equal the token's exact `iss` claim.
Tenant mapping is intentionally single-tenant per UI deployment.
Do not trust a `tid` string supplied by the browser or copied from an
unsigned JWT. Implement a verified tenant-membership/role mapping before
rolling out multi-tenant deployments.

In secure mode, interview API bearer tokens may be sent only to HTTPS
endpoints, or to loopback HTTP (`localhost`, `127.0.0.1`, `::1`).
**Do not run a public API over HTTP.**

When `INTERVIEW_AUTH_ENABLED=false`, the original demo UI still works
without OIDC, but its interview IDs are bearer-style links; do not expose
that configuration to real candidates. Production API creation refuses
auth-disabled startup.

## Threat limits and outstanding work

- Streamlit's OIDC client must validate the original identity token. The
  bridge **does not validate the OIDC cryptographic signature itself**;
  it only accepts `st.user` from the trusted Streamlit session.
- No live provider/Keycloak login or browser end-to-end test can be claimed
  until a real issuer, callback domain, client and secrets are configured.
  This PR tests the bridge with verified-session fixtures and uses the real
  FastAPI ownership backend in isolation tests.
- `st.login()` / `st.logout()` need a secured deployment domain,
  accurate callback URL, strong cookie secret and trusted HTTPS proxy.
- UI login does not protect direct calls to unrelated FastAPI endpoints.
  CV uploads and stored results still need independent authorization,
  user-specific retention and secure deletion.
- Multi-worker checkpoint concurrency, token/session revocation, rate
  limiting, incident logging, real provider integration, external JWT
  signature validation, backup/key rotation, and Issue #47 release
  vulnerability gates are separate work.
- HMAC server credentials are a BFF deployment tradeoff, **not** a
  replacement for identity-provider key management. Limit network and
  secret access to both trusted services and use a secret manager.

## Verification

```bash
uv run ruff check .
uv run pyright
uv run pytest -q tests/ui/test_oidc_interview_bearer.py
uv run pytest -q tests/ui/test_oidc_interview_api_integration.py
uv run pytest -q
```

Streamlit's current auth documentation:
- https://docs.streamlit.io/develop/concepts/connections/authentication
- https://docs.streamlit.io/develop/api-reference/user/st.login
- https://docs.streamlit.io/develop/api-reference/user/st.user
