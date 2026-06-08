# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    LWS_RECORDINGS_DIR=/app/data/recordings \
    LWS_OUTPUTS_DIR=/app/data/outputs \
    LWS_MODELS_DIR=/app/data/models \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_PORT=8501

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && curl -LsSf https://astral.sh/uv/install.sh | sh

ENV PATH="/root/.local/bin:/app/.venv/bin:$PATH"

COPY pyproject.toml README.md .python-version ./
COPY src ./src
COPY app.py ./app.py

RUN uv sync --no-dev

COPY .streamlit ./.streamlit
COPY data ./data

EXPOSE 8501
VOLUME ["/app/data"]

CMD ["uv", "run", "streamlit", "run", "app.py"]
