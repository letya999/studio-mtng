.PHONY: test docker preload

test:
	uv sync --extra dev
	uv run ruff check .
	uv run pytest

docker:
	docker compose build

preload:
	uv run lws-preload-model --model gigaam-v3-e2e-rnnt --quantization int8
