.DEFAULT_GOAL := help
WEB := apps/web

.PHONY: help install dev up down reset-db api web lint format typecheck test test-unit check hooks

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install: ## Install Python and web dependencies
	uv sync
	cd $(WEB) && npm ci

up: ## Start DynamoDB Local and the API in Docker
	docker compose up -d --build

down: ## Stop Docker services (data is kept)
	docker compose down

reset-db: ## Stop services and delete local DynamoDB data
	docker compose down --volumes

api: ## Run the API locally with auto-reload
	CLOUDPULSE_DYNAMODB_ENDPOINT=http://localhost:8001 uv run uvicorn cloudpulse_api.main:create_app --factory --reload --port 8080

web: ## Run the web dashboard locally
	cd $(WEB) && npm run dev -- --port 3100

dev: up web ## Start backend services in Docker, then the dashboard

lint: ## Lint Python and TypeScript
	uv run ruff check .
	uv run ruff format --check .
	cd $(WEB) && npm run lint && npm run format:check

format: ## Auto-format all code
	uv run ruff check --fix .
	uv run ruff format .
	cd $(WEB) && npm run format

typecheck: ## Type-check Python and TypeScript
	uv run mypy
	cd $(WEB) && npm run typecheck

test: ## Run all tests (DynamoDB integration tests need `make up`)
	uv run pytest
	cd $(WEB) && npm test

test-unit: ## Run tests that need no running services
	uv run pytest -m "not integration"
	cd $(WEB) && npm test

check: lint typecheck test ## Run everything CI runs

hooks: ## Install git pre-commit hooks
	uvx pre-commit install
