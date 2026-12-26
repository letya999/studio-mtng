check:
    uv sync --locked --extra dev
    uv run --no-sync python scripts/check-release.py version
    uv run --no-sync ruff check .
    uv run --no-sync pytest
    cd apps/desktop && bun install --frozen-lockfile
    cd apps/desktop && bun run check
    cd apps/desktop && bun run test
    cd apps/desktop && bun x --no-install playwright install --only-shell chromium
    cd apps/desktop && bun run test:ui
    cd apps/desktop && bun run build
    cd apps/desktop && bun run build:web
    cd apps/desktop && bun run build-storybook

check-web:
    uv sync --locked --extra dev
    uv run --no-sync python scripts/check-release.py version
    cd apps/desktop && bun install --frozen-lockfile
    cd apps/desktop && bun run build:web
    docker compose -f deploy/compose.yaml build web
    uv run --no-sync pytest tests/compose_web.py

dev:
    uv sync --extra desktop --extra diarization
    cd apps/desktop && bun install --frozen-lockfile
    cd apps/desktop && bun run dev

desktop-package:
    uv sync --extra desktop --extra diarization --extra bundle
    cd apps/desktop && bun install --frozen-lockfile
    uv run --no-sync python scripts/bundle-desktop.py
    cd apps/desktop && bun run build
    cd apps/desktop && bun run package
