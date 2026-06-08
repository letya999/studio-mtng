.PHONY: run test docker docker-gpu preload

run:
	uv sync
	uv run streamlit run app.py

test:
	uv sync --extra dev
	uv run ruff check .
	uv run pytest

docker:
	docker compose up --build

docker-gpu:
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build

preload:
	uv run lws-preload-model --model medium --device auto --compute-type int8
