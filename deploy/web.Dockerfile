FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS engine
WORKDIR /app
ENV UV_LINK_MODE=copy UV_NO_DEV=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --extra web --extra diarization
COPY src ./src
COPY README.md LICENSE.md NOTICE.md ./
RUN uv sync --locked --extra web --extra diarization --no-editable
COPY apps/desktop/dist/web ./public
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LWS_MODELS_DIR=/app/data/models \
    OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
USER 10001:10001
ENTRYPOINT ["/app/.venv/bin/python","-m","local_whisper_studio.web"]
