.PHONY: help install run dev migrate migrate-up migrate-down test lint format \
       docker-up docker-down docker-build seed clean

# ─── Variables ──────────────────────────────────────────────────
PYTHON   ?= python
PIP      ?= pip
APP_HOST ?= 0.0.0.0
APP_PORT ?= 8000

help:   ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m  %-18s\033[0m %s\n", $$1, $$2}'

# ─── Local Dev ──────────────────────────────────────────────────
install:  ## Install dependencies
	$(PIP) install -r requirements.txt

run:  ## Start production server
	uvicorn app.main:app --host $(APP_HOST) --port $(APP_PORT) --workers 4

dev:  ## Start dev server with auto-reload
	uvicorn app.main:app --host 127.0.0.1 --port $(APP_PORT) --reload

# ─── Database ───────────────────────────────────────────────────
migrate:  ## Generate new Alembic migration (msg=<description>)
	alembic revision --autogenerate -m "$(msg)"

migrate-up:  ## Apply all pending migrations
	alembic upgrade head

migrate-down:  ## Revert last migration
	alembic downgrade -1

seed:  ## Seed admin user and sample experts
	$(PYTHON) scripts/seed.py

# ─── Quality ────────────────────────────────────────────────────
test:  ## Run tests with coverage
	pytest

test-fast:  ## Run tests without slow / integration markers
	pytest -m "not slow and not integration"

lint:  ## Run linters
	$(PYTHON) -m py_compile app/main.py
	bandit -r app/ -ll --quiet
	@echo "Lint OK"

format:  ## Format code (requires black + isort)
	black app/ tests/
	isort app/ tests/

# ─── Docker ─────────────────────────────────────────────────────
docker-build:  ## Build Docker image
	docker compose build

docker-up:  ## Start all services (detached)
	docker compose up -d

docker-down:  ## Stop all services and remove volumes
	docker compose down -v

docker-logs:  ## Tail service logs
	docker compose logs -f

# ─── Housekeeping ───────────────────────────────────────────────
clean:  ## Remove caches and build artefacts
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf .pytest_cache htmlcov .coverage
