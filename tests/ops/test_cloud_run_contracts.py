"""Cloud Run deployment: service definition and deploy workflow (Phase 7)."""

from __future__ import annotations

import re
import string
from pathlib import Path

import yaml

from src.config.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "deploy/cloudrun/service.yaml"
WORKFLOW = ROOT / ".github/workflows/deploy-cloudrun.yml"
PLACEHOLDERS = {"SERVICE", "REGION", "IMAGE", "RUNTIME_SERVICE_ACCOUNT", "OAUTH_CLIENT_ID"}


def service() -> dict:
    text = SERVICE.read_text(encoding="utf-8")
    rendered = string.Template(text).substitute({p: f"<{p}>" for p in PLACEHOLDERS})
    return yaml.safe_load(rendered)


def containers() -> dict[str, dict]:
    return {c["name"]: c for c in service()["spec"]["template"]["spec"]["containers"]}


def env(container: dict) -> dict[str, dict]:
    return {e["name"]: e for e in container.get("env", [])}


def test_only_the_ui_receives_traffic_and_reaches_the_api_on_loopback() -> None:
    from src.ui.security.oidc_interview_bearer import _validate_target

    ui, api = containers()["ui"], containers()["api"]
    assert [p["containerPort"] for p in ui["ports"]] == [8501] and "ports" not in api
    url = env(ui)["INTERVIEW_API_URL"]["value"]
    assert url == "http://127.0.0.1:8000"
    _validate_target(url)  # the sign-in bridge accepts it


def test_both_containers_run_in_production_with_sign_in() -> None:
    for container in containers().values():
        values = env(container)
        assert values["ENV"]["value"] == "production"
        assert values["INTERVIEW_AUTH_ENABLED"]["value"] == "true"
        # The same secret in both: the UI signs what the API verifies.
        assert values["INTERVIEW_AUTH_HMAC_KEY"]["valueFrom"]["secretKeyRef"]["name"] == "interview-auth-hmac-key"


def test_no_secret_values_in_the_definition() -> None:
    for container in containers().values():
        for name, item in env(container).items():
            if re.search(r"KEY|SECRET|PASSWORD|TOKEN", name):
                assert "valueFrom" in item and "value" not in item, name


def test_every_variable_is_a_known_setting() -> None:
    # Settings rejects unknown keys; a typo would stop the container.
    known = set(Settings.model_fields)
    for container in containers().values():
        assert set(env(container)) <= known, set(env(container)) - known


def test_streamlit_secrets_are_mounted_where_the_ui_reads_them() -> None:
    ui = containers()["ui"]
    mount = ui["volumeMounts"][0]["mountPath"]
    volume = service()["spec"]["template"]["spec"]["volumes"][0]["secret"]
    assert f"--secrets.files={mount}/{volume['items'][0]['path']}" in ui["args"]
    assert not mount.startswith("/app/.streamlit")  # would hide config.toml


def test_single_instance_scale_to_zero_and_api_starts_first() -> None:
    annotations = service()["spec"]["template"]["metadata"]["annotations"]
    assert annotations["autoscaling.knative.dev/minScale"] == "0"
    assert annotations["autoscaling.knative.dev/maxScale"] == "1"  # SQLite
    assert yaml.safe_load(annotations["run.googleapis.com/container-dependencies"]) == {"ui": ["api"]}
    api = env(containers()["api"])
    assert api["SEMANTIC_RETRIEVAL_ENABLED"]["value"] == "false"
    assert api["VOICE_ENABLED"]["value"] == "false"


def test_workflow_deploys_tested_main_without_stored_keys() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    triggers = workflow[True]  # YAML 1.1 reads `on:` as True
    job = workflow["jobs"]["deploy"]

    assert triggers["workflow_run"] == {"workflows": ["CI"], "types": ["completed"], "branches": ["main"]}
    assert "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    condition = " ".join(job["if"].split())
    assert "vars.GCP_PROJECT_ID != ''" in condition and "conclusion == 'success'" in condition
    # Only trusted code: a push run of this repository on main, never a PR
    # (a fork's branch may also be called main).
    for guard in (
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_branch == 'main'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "github.ref == 'refs/heads/main'",
    ):
        assert guard in condition, guard
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "workload_identity_provider" in text and "credentials_json" not in text
    assert "head_sha" in text  # deploys the commit CI tested


def test_workflow_renders_every_placeholder() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    listed = set(re.search(r"envsubst '([^']+)'", text).group(1).replace("$", "").replace("{", "").replace("}", "").split())
    used = set(re.findall(r"\$\{([A-Z_]+)\}", SERVICE.read_text(encoding="utf-8")))
    assert used == PLACEHOLDERS == listed


def test_smoke_test_tolerates_a_not_yet_public_first_deployment() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    smoke = text[text.index("- name: Smoke test"):]
    assert "401|403)" in smoke and "::warning::" in smoke and "exit 1" in smoke


def test_cloud_run_keeps_interviews_in_postgres() -> None:
    api = env(containers()["api"])
    assert api["INTERVIEW_DATABASE_URL"]["valueFrom"]["secretKeyRef"]["name"] == "interview-database-url"
    assert "--build-arg WITH_POSTGRES=true" in WORKFLOW.read_text(encoding="utf-8")
    requirements = (ROOT / "requirements-postgres.txt").read_text(encoding="utf-8")
    assert "langgraph-checkpoint-postgres" in requirements and "psycopg-pool" in requirements


def test_ci_runs_the_interview_suites_on_postgres() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    job = ci["jobs"]["interview-postgres"]
    run = next(step for step in job["steps"] if "INTERVIEW_TEST_DATABASE_URL" in step.get("env", {}))
    assert "tests/api" in run["run"] and "test_postgres_interview_storage.py" in run["run"]
    assert job["services"]["postgres"]["image"].startswith("postgres:")
