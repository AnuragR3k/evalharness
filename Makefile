PYTHON := $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)
COMPOSE := docker compose

.PHONY: install dev-api dev-worker test lint typecheck docker-up docker-down

install:
	$(PYTHON) -m pip install -e ".[dev]"

dev-api:
	$(PYTHON) -m evalharness api

dev-worker:
	$(PYTHON) -m evalharness worker

test:
	$(PYTHON) -m pytest -q

lint:
	$(PYTHON) -m ruff check .

typecheck:
	$(PYTHON) -m mypy --ignore-missing-imports evalharness

docker-up:
	$(COMPOSE) up -d --build

docker-down:
	$(COMPOSE) down
