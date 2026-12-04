# Deployment: Google Cloud Run (Phase 7)

The app runs as **one Cloud Run service with two containers**: the Streamlit
UI receives the traffic, and the FastAPI API runs next to it in the same
instance. The UI reaches the API on loopback (`http://127.0.0.1:8000`), which
the sign-in bridge requires for bearer tokens. This is the same layout as
`docker-compose.yml`, where the UI shares the API's network.

```text
browser --HTTPS--> Cloud Run instance
                   ├── ui   (Streamlit, :8501, Google sign-in)
                   │     └── http://127.0.0.1:8000 + short-lived bearer
                   └── api  (FastAPI, :8000, not reachable from outside)
```

- **Definition:** `deploy/cloudrun/service.yaml`.
- **Automation:** `.github/workflows/deploy-cloudrun.yml` builds the image,
  pushes it to Artifact Registry and deploys after CI passes on `main`; it can
  also be started by hand. It does nothing until the repository variables
  below exist.
- **No keys in GitHub:** the workflow authenticates with Workload Identity
  Federation.

> These steps were written against the Cloud Run, IAM and Secret Manager
> documentation, but have **not been run against a real project yet**. Report
> anything that differs and update this page.

## What the cloud demo offers

| | Cloud demo |
| --- | --- |
| Sign-in | Google account (`st.login`), production mode |
| Interview, report, history, progress, spaced repetition | ✅ |
| CV analysis, voice mode, Benchmark Dashboard | ❌ Production denies these routes until CV and audio processing run in an isolated worker ([production-api-exposure](production-api-exposure.md)). The menu hides them. |
| Semantic retrieval | Off (`SEMANTIC_RETRIEVAL_ENABLED=false`): no embedding model download; the rules and the priority formula choose the questions. |
| Data | **Persistent** in PostgreSQL (a free Neon database, step 5): interviews, history and the ownership table survive scale-to-zero and new deployments. |
| Instances | 0 to 1. The ownership gate is a PostgreSQL advisory lock, so more instances would also be safe. |

## One-time setup

You need a Google Cloud project with billing enabled. Cloud Run, Artifact
Registry and Secret Manager have free tiers; set a budget alert anyway (step
7).

Run these commands in [Cloud Shell](https://shell.cloud.google.com) or a
terminal with `gcloud`. Replace the values in the first block.

### 1. Variables and APIs

```bash
PROJECT_ID=your-project-id
REGION=europe-west1
GITHUB_REPO=ipekgulsencelik/ai-engineer-interview-agent
SERVICE=interview-agent

gcloud config set project "$PROJECT_ID"
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
APP_URL="https://${SERVICE}-${PROJECT_NUMBER}.${REGION}.run.app"
echo "$APP_URL"

gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com
```

`APP_URL` is the address the service will get; the OAuth client in step 4
needs it before the first deployment.

### 2. Image repository

```bash
gcloud artifacts repositories create interview-agent \
  --repository-format=docker --location="$REGION"
```

Images are about 2.3 GB. Artifact Registry's free tier is 0.5 GB, so delete
old images now and then (Console → Artifact Registry), or add a cleanup
policy that keeps the latest few.

### 3. Service accounts

```bash
gcloud iam service-accounts create interview-runtime --display-name="Interview agent runtime"
gcloud iam service-accounts create interview-deployer --display-name="Interview agent deployer"
RUNTIME="interview-runtime@${PROJECT_ID}.iam.gserviceaccount.com"
DEPLOYER="interview-deployer@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$DEPLOYER" --role=roles/run.admin
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$DEPLOYER" --role=roles/artifactregistry.writer
gcloud iam service-accounts add-iam-policy-binding "$RUNTIME" \
  --member="serviceAccount:$DEPLOYER" --role=roles/iam.serviceAccountUser
```

- **`interview-runtime`** is the identity the running service uses. It only
  reads its secrets (step 5).
- **`interview-deployer`** is what GitHub Actions acts as. It can deploy
  Cloud Run and push images.

### 4. Google sign-in (OAuth client)

In the Console, open **Google Auth Platform**:

1. **Branding:** set the app name and support email.
2. **Audience:** choose *External*. While the app is in *Testing*, only the
   test users you add can sign in; publish it to let any Google account in.
3. **Clients → Create client:**
   - Type *Web application*.
   - **Authorized redirect URI:** `$APP_URL/oauth2callback`, e.g.
     `https://interview-agent-123456789.europe-west1.run.app/oauth2callback`.
4. Copy the **client ID** and **client secret**.

### 5. Secrets

Values go into Secret Manager, never into the repository or GitHub.

```bash
# Shared HMAC key between the UI and the API (no trailing newline).
python3 -c "import secrets, sys; sys.stdout.write(secrets.token_urlsafe(48))" \
  | gcloud secrets create interview-auth-hmac-key --data-file=-

# Groq key for grading (https://console.groq.com/keys).
read -rs GROQ_KEY && printf %s "$GROQ_KEY" | gcloud secrets create groq-api-key --data-file=-

# Streamlit sign-in settings.
read -r CLIENT_ID
read -rs CLIENT_SECRET
COOKIE_SECRET=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")
cat > /tmp/streamlit-secrets.toml <<TOML
[auth]
redirect_uri = "${APP_URL}/oauth2callback"
cookie_secret = "${COOKIE_SECRET}"
client_id = "${CLIENT_ID}"
client_secret = "${CLIENT_SECRET}"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
TOML
gcloud secrets create streamlit-secrets --data-file=/tmp/streamlit-secrets.toml
rm /tmp/streamlit-secrets.toml

# PostgreSQL for interviews and ownership: create a free project at
# https://neon.tech and copy its connection string (Dashboard → Connect).
# Pooled or direct both work: the ownership lock is transaction-scoped. It
# looks like
# postgresql://user:password@ep-...-pooler.REGION.aws.neon.tech/neondb?sslmode=require
read -rs DATABASE_URL && printf %s "$DATABASE_URL" \
  | gcloud secrets create interview-database-url --data-file=-

for secret in interview-auth-hmac-key groq-api-key streamlit-secrets interview-database-url; do
  gcloud secrets add-iam-policy-binding "$secret" \
    --member="serviceAccount:$RUNTIME" --role=roles/secretmanager.secretAccessor
done
```

### 6. GitHub → Google Cloud trust (Workload Identity Federation)

```bash
gcloud iam workload-identity-pools create github --location=global --display-name="GitHub"
gcloud iam workload-identity-pools providers create-oidc github-repo \
  --location=global --workload-identity-pool=github \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --attribute-condition="assertion.repository == '${GITHUB_REPO}'"

gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/${GITHUB_REPO}"

echo "projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/providers/github-repo"
```

Only workflows from this repository can act as the deployer.

### 7. Budget alert

Console → **Billing → Budgets & alerts → Create budget**:

- Scope: this project.
- Amount: e.g. 5 USD per month.
- Alerts at 50%, 90% and 100%.

Alerts are emails; a budget does not stop spending by itself. With at most
one instance and scale to zero, normal demo use stays within the free tiers.

### 8. GitHub settings

Repository → **Settings → Secrets and variables → Actions → Variables**:

| Variable | Value |
| --- | --- |
| `GCP_PROJECT_ID` | your project id |
| `GCP_REGION` | e.g. `europe-west1` |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | the `projects/…/providers/github-repo` line from step 6 |
| `GCP_DEPLOY_SERVICE_ACCOUNT` | `interview-deployer@PROJECT_ID.iam.gserviceaccount.com` |
| `GCP_RUNTIME_SERVICE_ACCOUNT` | `interview-runtime@PROJECT_ID.iam.gserviceaccount.com` |
| `GOOGLE_OAUTH_CLIENT_ID` | the client ID from step 4 (not secret) |

Optional: `CLOUD_RUN_SERVICE` (default `interview-agent`),
`ARTIFACT_REPOSITORY` (default `interview-agent`).

Then create the **Settings → Environments → `cloud-run`** environment.
Requiring yourself as a reviewer there is recommended: every deployment then
waits for your approval.

**Which code can deploy.** The deploy job holds the deployer identity and the
production secrets, so it only runs:

- after a successful CI run that was a **push** to `main` of **this**
  repository, or
- when started by hand on `main`.

CI also runs for pull requests, and a fork's branch can be called `main`.
The Workload Identity condition in step 6 cannot tell these apart, because a
`workflow_run` triggered by a fork's pull request still runs in this
repository. The workflow's `if:` condition is what excludes them
(`tests/ops/test_cloud_run_contracts.py` keeps it in place).

## First deployment

1. **Deploy:** Actions → **Deploy to Cloud Run** → *Run workflow*. Later
   deployments run by themselves after CI passes on `main`.
2. **Open the service to the internet** (once):

   ```bash
   gcloud run services add-iam-policy-binding "$SERVICE" --region="$REGION" \
     --member=allUsers --role=roles/run.invoker
   ```

   If an organization policy refuses `allUsers` (domain restricted sharing),
   the project's organization admin has to allow it for this project.
3. **Check it:** open `APP_URL`, sign in with Google and run an interview.
   The workflow's last step checks `/_stcore/health`. Before step 2 it can
   only report "deployed, not public yet" as a warning, which is expected
   the first time.

## Uptime check

Console → **Monitoring → Uptime checks → Create**:

- Protocol HTTPS, host `APP_URL` without `https://`, path `/_stcore/health`.
- Check every 15 minutes.
- Alert to your email.

Each check wakes the instance, which counts as instance time; a few checks
per hour stay within the free tier. Interviews do not depend on the instance
staying up, because they are stored in PostgreSQL.

## Operations

- **Logs:** Console → Cloud Run → `interview-agent` → Logs. Choose the `ui`
  or `api` container.
- **Roll back:** Cloud Run → Revisions → pick an earlier revision → *Manage
  traffic* → 100%.
- **Rotate a secret:** add a new version (`gcloud secrets versions add …`).
  The service reads `latest` when it starts a new instance; deploy again to
  apply it right away. The HMAC key must stay identical for the two
  containers, which holds because both read the same secret.
- **Database:** the tables (LangGraph checkpoints, `interview_owners`,
  `interview_deleted_sessions`) are created on first start. Neon's free
  tier suspends an idle database and wakes it on the next connection, which
  adds a second or so to the first request after a long idle.
- **Stop it:** `gcloud run services delete interview-agent --region "$REGION"`.
  Delete old images in Artifact Registry as well, and the Neon project if
  you no longer need the data.

## Next steps

- **CV and voice in the cloud:** an isolated, deadline-limited worker for
  PDF and audio processing, which is the condition for opening those routes
  in production.
