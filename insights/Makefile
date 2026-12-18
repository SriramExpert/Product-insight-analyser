# GNU Make; recipes work with Windows cmd.exe and POSIX shells.
.DEFAULT_GOAL := help

UV ?= uv
RUN = $(UV) run --no-sync
BRIEF ?= config/briefs/dental_ai_receptionist_us.yaml
PORT ?= 8000
RUN_ID ?=
FORMAT ?= md

.PHONY: help setup lint format format-check test check test-postgres \
        dry-run run run-live api api-live db-up db-init db-stop \
        report cost resume

help:
	@echo "setup          Install locked dependencies into .venv"
	@echo "check          Run lint, formatting checks and offline tests"
	@echo "lint           Check Python code with Ruff"
	@echo "format         Format Python code with Ruff"
	@echo "test           Run offline tests"
	@echo "test-postgres  Start/init the local DB and include PostgreSQL tests"
	@echo "dry-run        Estimate the brief without network calls"
	@echo "run            Generate an offline fixture report"
	@echo "api            Serve the offline fixture API on localhost"
	@echo "db-up          Start local PostgreSQL/pgvector"
	@echo "db-init        Start the database and initialize its schema"
	@echo "db-stop        Stop the database, preserving its volume"
	@echo "report         Print a fixture report; requires RUN_ID"
	@echo "cost           Print fixture run costs; requires RUN_ID"
	@echo "resume         Resume a fixture run; requires RUN_ID"
	@echo "run-live       Run live research using configured credentials/budgets"
	@echo "api-live       Serve the configured live API on localhost"
	@echo "Options: BRIEF=path PORT=8000 RUN_ID=uuid FORMAT=md or json"

setup:
	$(UV) sync --locked --extra dev

lint:
	$(RUN) ruff check src tests

format:
	$(RUN) ruff format src tests

format-check:
	$(RUN) ruff format --check src tests

test:
	$(RUN) pytest -q

check: lint format-check test

test-postgres: export INSIGHTS_TEST_POSTGRES := 1
test-postgres: db-init
	$(RUN) pytest -q

dry-run:
	$(RUN) insights run --brief "$(BRIEF)" --dry-run

run:
	$(RUN) insights run --brief "$(BRIEF)" --fixture

run-live:
	$(RUN) insights run --brief "$(BRIEF)"

api:
	$(RUN) insights serve --fixture --port "$(PORT)"

api-live:
	$(RUN) insights serve --port "$(PORT)"

db-up:
	docker compose up -d --wait

db-init: db-up
	$(RUN) insights db init

db-stop:
	docker compose stop

report:
	$(if $(strip $(RUN_ID)),,$(error RUN_ID is required; use make report RUN_ID=uuid))
	$(RUN) insights report --run-id "$(RUN_ID)" --format "$(FORMAT)" --fixture

cost:
	$(if $(strip $(RUN_ID)),,$(error RUN_ID is required; use make cost RUN_ID=uuid))
	$(RUN) insights cost --run-id "$(RUN_ID)" --fixture

resume:
	$(if $(strip $(RUN_ID)),,$(error RUN_ID is required; use make resume RUN_ID=uuid))
	$(RUN) insights run --resume "$(RUN_ID)" --fixture
