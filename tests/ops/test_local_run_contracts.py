"""One-command local run: .env.example, Dockerfile and docker-compose.yml."""

from __future__ import annotations

from pathlib import Path

import yaml

from src.config.settings import Settings

ROOT = Path(__file__).resolve().parents[2]


def example_keys() -> dict[str, str]:
    values = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def test_env_example_lists_every_setting_and_nothing_else() -> None:
    keys = set(example_keys())
    fields = set(Settings.model_fields)

    assert fields - keys == set(), "add these settings to .env.example"
    # Settings forbids unknown keys: one would stop the API from starting.
    assert keys - fields == set(), "unknown keys in .env.example"


def test_env_example_loads_and_holds_no_secrets() -> None:
    values = example_keys()
    settings = Settings(_env_file=ROOT / ".env.example")  # type: ignore[call-arg]

    assert settings.INTERVIEW_AUTH_ENABLED is False and settings.VOICE_ENABLED is False
    for secret in ("GROQ_API_KEY", "INTERVIEW_AUTH_HMAC_KEY", "ELEVENLABS_API_KEY"):
        assert values[secret] == "", f"{secret} must be empty in the example"


def test_dev_image_is_multi_stage_and_unprivileged() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "AS builder" in dockerfile and "AS runtime" in dockerfile
    assert "COPY --from=builder /app/.venv /app/.venv" in dockerfile
    assert "uv sync --frozen --no-dev --no-install-project" in dockerfile
    assert "USER 10001:10001" in dockerfile and "HEALTHCHECK" in dockerfile
    # Only Streamlit's config, never secrets.toml; no runtime state baked in.
    assert "COPY .streamlit/config.toml" in dockerfile and "COPY .streamlit " not in dockerfile
    assert "COPY data/app" not in dockerfile and "COPY . ." not in dockerfile
    # Streamlit adds only the script's folder to sys.path; the UI imports `src`.
    assert "PYTHONPATH=/app" in dockerfile
    # `uv run` would re-sync at start and drop the optional voice packages.
    runtime_stage = dockerfile.split(" AS runtime", 1)[1]  # any base image tag
    assert "uv run" not in runtime_stage


def test_compose_runs_api_and_ui_with_persistent_state() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    api, ui = compose["services"]["api"], compose["services"]["ui"]

    assert {"127.0.0.1:8000:8000", "127.0.0.1:8501:8501"} <= set(api["ports"]) and "ports" not in ui
    # Loopback inside the API's namespace: accepted by the OIDC bearer bridge,
    # which refuses plaintext non-loopback targets when sign-in is on.
    assert ui["network_mode"] == "service:api"
    assert ui["environment"]["INTERVIEW_API_URL"] == "http://127.0.0.1:8000"
    assert ui["depends_on"]["api"]["condition"] == "service_healthy"
    assert "app-data:/app/data/app" in api["volumes"]
    assert any(v.endswith(":ro") and "market_data" in v for v in api["volumes"])
    for service in (api, ui):
        assert service["env_file"] == [{"path": ".env", "required": False}]
    assert set(compose["volumes"]) == {"app-data", "models", "chroma"}


def test_build_context_excludes_local_state_and_secrets() -> None:
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for entry in ("data/app/", "data/models/", ".streamlit/secrets.toml", ".env"):
        assert entry in ignore


def test_compose_ui_api_url_passes_the_sign_in_bridge_check() -> None:
    from src.ui.security.oidc_interview_bearer import _validate_target

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    _validate_target(compose["services"]["ui"]["environment"]["INTERVIEW_API_URL"])


def test_dependabot_does_not_jump_the_python_version() -> None:
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
    docker = next(u for u in config["updates"] if u["package-ecosystem"] == "docker")
    ignored = {i["dependency-name"]: set(i["update-types"]) for i in docker["ignore"]}

    assert ignored["python"] == {"version-update:semver-major", "version-update:semver-minor"}


def test_cpu_torch_image_follows_uv_lock() -> None:
    """The CPU torch build must match the locked torch and skip exactly its
    GPU packages; a lock update that changes either must update the image."""
    import re
    import tomllib

    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {p["name"]: p for p in lock["package"]}
    gpu = {n for n in packages if n.startswith(("nvidia-", "cuda-")) or n == "triton"}
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    version = re.search(r"ARG TORCH_VERSION=(\S+)", dockerfile)
    listed = re.search(r'ARG GPU_PACKAGES="([^"]+)"', dockerfile)
    assert version and listed
    assert version.group(1) == packages["torch"]["version"]
    assert set(listed.group(1).replace("\\", " ").split()) == gpu | {"torch"}
    assert "ARG TORCH_VARIANT=cpu" in dockerfile


def test_semantic_retrieval_follows_the_setting(monkeypatch) -> None:
    from src.config.settings import settings
    from src.infrastructure.containers.service_container import ServiceContainer

    monkeypatch.setattr(settings, "SEMANTIC_RETRIEVAL_ENABLED", False)
    off = ServiceContainer(interview_db_path=None)
    explicit = ServiceContainer(interview_db_path=None, use_semantic_retrieval=True)

    assert off._use_semantic_retrieval is False and explicit._use_semantic_retrieval is True
