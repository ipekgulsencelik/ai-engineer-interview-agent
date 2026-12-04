# Local and demo image for the API and the Streamlit UI (one image, two
# commands; see docker-compose.yml). Production uses Dockerfile.release.
#
#   docker compose up --build                  # API :8000, UI :8501
#   docker compose build --build-arg WITH_VOICE=true
#   docker compose build --build-arg TORCH_VARIANT=cuda   # GPU torch from uv.lock
#   docker compose build --build-arg WITH_POSTGRES=true   # INTERVIEW_DATABASE_URL

# ---- builder: resolve the locked environment once ---------------------------
FROM python:3.11-slim AS builder

ENV UV_FROZEN=1 \
    UV_NO_DEV=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

RUN python -m pip install --no-cache-dir "uv>=0.9,<1"
WORKDIR /app

# Dependencies only, so code changes do not reinstall them.
COPY pyproject.toml uv.lock README.md ./

# torch from PyPI on Linux ships the CUDA libraries (~5 GB), but the app only
# runs on CPU (embeddings, Whisper int8). TORCH_VARIANT=cpu (default) installs
# every locked dependency except torch and its GPU packages, then the CPU
# build of the same torch version. TORCH_VARIANT=cuda keeps the lock as is.
ARG TORCH_VARIANT=cpu
ARG TORCH_VERSION=2.11.0
ARG GPU_PACKAGES="torch triton cuda-bindings cuda-pathfinder cuda-toolkit \
    nvidia-cublas nvidia-cuda-cupti nvidia-cuda-nvrtc nvidia-cuda-runtime \
    nvidia-cudnn-cu13 nvidia-cufft nvidia-cufile nvidia-curand nvidia-cusolver \
    nvidia-cusparse nvidia-cusparselt-cu13 nvidia-nccl-cu13 nvidia-nvjitlink \
    nvidia-nvshmem-cu13 nvidia-nvtx"
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$TORCH_VARIANT" = "cpu" ]; then \
        uv sync --frozen --no-dev --no-install-project \
            $(printf -- '--no-install-package %s ' $GPU_PACKAGES) \
        && uv pip install --python /app/.venv/bin/python --no-deps \
            --index-url https://download.pytorch.org/whl/cpu \
            "torch==${TORCH_VERSION}+cpu"; \
    else \
        uv sync --frozen --no-dev --no-install-project; \
    fi

# Optional voice mode packages (faster-whisper, piper); uv.lock is unchanged.
ARG WITH_VOICE=false
COPY requirements-voice.txt ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$WITH_VOICE" = "true" ]; then \
        uv pip install --python /app/.venv/bin/python -r requirements-voice.txt; \
    fi

# Optional PostgreSQL storage (INTERVIEW_DATABASE_URL); uv.lock is unchanged.
ARG WITH_POSTGRES=false
COPY requirements-postgres.txt ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$WITH_POSTGRES" = "true" ]; then \
        uv pip install --python /app/.venv/bin/python -r requirements-postgres.txt; \
    fi

# ---- runtime: no build tools, unprivileged user -----------------------------
FROM python:3.11-slim AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    # The project itself is not installed (--no-install-project): make `src`
    # importable for `streamlit run src/ui/app.py`, which only adds src/ui.
    PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Model downloads (embeddings, Whisper) go to the data volume, not the image.
    HF_HOME=/app/data/models \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app
RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin appuser

COPY --from=builder /app/.venv /app/.venv
COPY src ./src
COPY .streamlit/config.toml ./.streamlit/config.toml
# Read-only inputs the app needs; runtime state goes to /app/data/app.
COPY data/question_bank ./data/question_bank
COPY data/market_data/job_postings.example.json ./data/market_data/job_postings.example.json
RUN mkdir -p /app/data/app /app/data/models /app/data/chroma \
    && chown -R 10001:10001 /app/data

USER 10001:10001
EXPOSE 8000 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/', timeout=3).close()" || exit 1

CMD ["uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
