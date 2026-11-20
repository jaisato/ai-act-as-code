.PHONY: init up down test test-unit lint contracts smoke ci eval train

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

ci: lint test-unit test eval eval-quality test-analytics

eval:
	python3 scripts/model_tool.py eval

train:
	python3 scripts/model_tool.py train

.PHONY: up-inference eval-live
up-inference: init
	python3 scripts/prepare_inference.py
	docker compose --env-file .local/inference/runtime.env -f compose.yaml -f compose.override.yaml -f compose.inference.yaml up --build --wait --wait-timeout 180

eval-live:
	docker compose --env-file .local/inference/runtime.env -f compose.yaml -f compose.override.yaml -f compose.inference.yaml exec -T worker aac eval-live --split test --limit 24

.PHONY: up-archive
up-archive: init
	docker compose --profile archive build archiver
	python3 scripts/init_archive_local.py
	docker compose -f compose.yaml -f compose.override.yaml -f compose.archive.local.yaml --profile archive up --build --wait --wait-timeout 180

.PHONY: test-analytics audit
test-analytics:
	python3 scripts/test_analytics.py

audit:
	python3 scripts/archive_smoke.py

.PHONY: eval-quality
eval-quality:
	python3 scripts/model_tool.py eval-quality
	python3 scripts/model_tool.py eval-quality --verify-faulty-fixture
