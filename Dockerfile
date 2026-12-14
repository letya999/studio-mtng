# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    LWS_RECORDINGS_DIR=/app/data/recordings \
    LWS_OUTPUTS_DIR=/app/data/outputs \
    LWS_MODELS_DIR=/app/data/models

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && curl -LsSf https://astral.sh/uv/install.sh | sh

ENV PATH="/root/.local/bin:/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock README.md LICENSE.md NOTICE.md .python-version ./
COPY src ./src

RUN uv sync --locked --no-dev --extra diarization

RUN mkdir -p /app/data/recordings /app/data/outputs /app/data/models

VOLUME ["/app/data"]

ENTRYPOINT ["lws-transcribe"]
CMD ["--help"]
