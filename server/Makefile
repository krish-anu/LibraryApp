.DEFAULT_GOAL := build

IMAGE ?= libraryapp-server
CONTAINER ?= libraryapp-server
ENV_FILE ?= .env.local
HOST_PORT ?= 8000
CONTAINER_PORT ?= 8000
PYTHON ?= $(or $(wildcard .venv/bin/python),python3)
TEST_DATABASE_URL ?= postgresql+psycopg2://postgres:postgres@localhost:15432/libraryapp_test
PYTEST = TEST_DATABASE_URL="$(TEST_DATABASE_URL)" $(PYTHON) -m pytest

.PHONY: help install db test test-critical test-live-auth test-all coverage validate build run run-detached stop logs remove-all-containers remove-container dev migrate seed

help:
	@printf '%s\n' 'make install          Install Python development dependencies' \
		'make db               Start PostgreSQL with Docker Compose' \
		'make dev              Start FastAPI (ENV_FILE=.env.local, HOST_PORT=8000)' \
		'make migrate / seed   Apply schema changes or seed local data' \
		'make test / validate  Run tests against the disposable PostgreSQL database' \
		'make coverage         Run local tests with coverage' \
		'make test-live-auth   Run live Asgardeo tests' \
		'make build / run      Build the Docker image or start Compose'

install:
	$(PYTHON) -m pip install -r requirements-dev.txt

db:
	docker compose up -d --wait postgres

test:
	$(PYTEST) tests --ignore=tests/live_auth -q

test-critical:
	$(PYTEST) tests/integration/critical_flows tests/unit -q

test-live-auth:
	$(PYTEST) tests/live_auth -q -m live_auth

test-all:
	$(PYTEST) tests -q

coverage:
	$(PYTEST) tests --ignore=tests/live_auth --cov=app --cov=services --cov-report=term-missing

validate: test

build:
	docker build -t $(IMAGE) .

run: build remove-container
	docker compose up --build

run-detached: build remove-container
	docker compose up -d --build

stop:
	docker stop $(CONTAINER)

logs:
	docker logs -f $(CONTAINER)

remove-container:
	@id=$$(docker ps -aq -f name=^/$(CONTAINER)$$); \
	if [ -n "$$id" ]; then \
		docker rm -f $(CONTAINER); \
	fi

remove-all-containers:
	@ids=$$(docker ps -aq); \
	if [ -n "$$ids" ]; then \
		docker rm -f $$ids; \
	else \
		echo "No Docker containers found."; \
	fi

dev:
	ENV_FILE="$(ENV_FILE)" $(PYTHON) -m uvicorn app.main:app --host 0.0.0.0 --port "$(HOST_PORT)" --reload

migrate:
	ENV_FILE="$(ENV_FILE)" $(PYTHON) scripts/migrations/migrate_startup_schema.py

seed:
	ENV_FILE="$(ENV_FILE)" $(PYTHON) scripts/seeding/seed_db.py
