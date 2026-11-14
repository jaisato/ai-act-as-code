.PHONY: init up down test test-unit lint contracts smoke ci eval

init:
	python3 scripts/init_local.py

up: init
	docker compose up --build --wait --wait-timeout 180

down:
	docker compose down

test-unit:
	uv run --frozen pytest tests/unit

lint:
	uv run --frozen ruff check .
	uv run --frozen ruff format --check .
	uv run --frozen mypy

contracts:
	uv run --frozen aac contracts --output contracts

test: init
	python3 scripts/test_docker.py

smoke:
	python3 scripts/smoke.py

ci: lint test-unit test

eval:
	@echo 'Model and fairness evaluations are pending phase 2/4; no passing evaluation exists.'
	@exit 2
