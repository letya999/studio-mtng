. "$PSScriptRoot\scripts\install-uv.ps1"
uv sync --extra dev
uv run ruff check .
uv run pytest
