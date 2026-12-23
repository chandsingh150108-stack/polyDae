SHELL := /bin/bash
.DEFAULT_GOAL := help

# Prefer Docker Compose for seed/eval/test; fall back to the local uv environment.
COMPOSE := $(shell if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then echo "docker compose"; fi)

ifeq ($(strip $(COMPOSE)),)
EXEC := uv run --no-sync
EXEC_NOTE := Docker Compose unavailable; using local .venv via uv run --no-sync
NEED_LOCAL_ENV := check-local-env
else
EXEC := $(COMPOSE) run --rm api
EXEC_NOTE := running inside the api container via $(COMPOSE)
NEED_LOCAL_ENV :=
endif

.PHONY: help setup seed eval test fetch-sources run check-local-env

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*## "; printf "Usage: make <target>\n\nTargets:\n"} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-15s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

check-local-env:
	@if [ ! -x .venv/bin/python ]; then \
	    echo "error: local .venv not found. Run: uv venv .venv && uv pip install -r requirements.txt" >&2; \
	    exit 1; \
	fi

setup: ## Print host/toolchain diagnostics and remediation hints
	@echo "== polyDae setup diagnostics =="
	@echo "Host UID/GID: $$(id -u):$$(id -g)"
	@ok=1; \
	if [ -x .venv/bin/python ]; then printf '  [ok]   venv     .venv (%s)\n' "$$(.venv/bin/python --version 2>&1)"; else printf '  [MISS] venv     run: uv venv .venv && uv pip install -r requirements.txt\n'; ok=0; fi; \
	if command -v uv >/dev/null 2>&1; then printf '  [ok]   uv       %s\n' "$$(uv --version)"; else printf '  [MISS] uv       install uv: https://docs.astral.sh/uv/getting-started/installation/\n'; ok=0; fi; \
	if command -v python3 >/dev/null 2>&1; then printf '  [ok]   python   %s\n' "$$(python3 --version 2>&1)"; else printf '  [MISS] python   install Python >= 3.11\n'; ok=0; fi; \
	if command -v docker >/dev/null 2>&1; then printf '  [ok]   docker   %s\n' "$$(docker --version)"; if docker compose version >/dev/null 2>&1; then printf '  [ok]   compose  %s\n' "$$(docker compose version)"; else printf '  [MISS] compose  install Docker Compose v2\n'; ok=0; fi; else printf '  [MISS] docker   install Docker Engine + Compose v2: https://docs.docker.com/engine/install/\n'; ok=0; fi; \
	if [ -f .env ]; then printf '  [ok]   .env     present\n'; else printf '  [MISS] .env     run: cp .env.example .env\n'; ok=0; fi; \
	if [ -d data ]; then printf '  [ok]   data/    present (%s)\n' "$$(stat -c '%a %U:%G' data 2>/dev/null || echo unknown)"; else printf '  [MISS] data/    run: mkdir -p data && chmod 700 data\n'; ok=0; fi; \
	ollama_url="$${OLLAMA_HOST:-http://127.0.0.1:11434}"; \
	if command -v curl >/dev/null 2>&1 && tags=$$(curl -fsS --max-time 2 "$$ollama_url/api/tags" 2>/dev/null); then \
	    printf '  [ok]   ollama   reachable at %s\n' "$$ollama_url"; \
	    if printf '%s' "$$tags" | grep -q '"qwen2.5:1.5b"'; then printf '  [ok]   model    qwen2.5:1.5b present\n'; else printf '  [MISS] model    run: ollama pull qwen2.5:1.5b\n'; ok=0; fi; \
	else printf '  [MISS] ollama   start Ollama (https://ollama.com) and ensure %s is reachable; then: ollama pull qwen2.5:1.5b\n' "$$ollama_url"; ok=0; fi; \
	if [ -f scripts/fetch_sources.py ]; then printf '  [ok]   sources  scripts/fetch_sources.py present (run make fetch-sources)\n'; else printf '  [MISS] sources  scripts/fetch_sources.py not present yet\n'; ok=0; fi; \
	if [ "$$ok" -eq 1 ]; then echo "Result: all checked prerequisites look ready."; else echo "Result: prerequisites missing; run the suggested commands above."; fi

seed: $(NEED_LOCAL_ENV) ## Seed deterministic synthetic data
	@echo "[make] seed: $(EXEC_NOTE)"
	@$(EXEC) python scripts/seed.py

eval: $(NEED_LOCAL_ENV) ## Run evaluation and refresh report artifacts
	@echo "[make] eval: $(EXEC_NOTE)"
	@$(EXEC) python eval/run_eval.py

test: $(NEED_LOCAL_ENV) ## Run the test suite
	@echo "[make] test: $(EXEC_NOTE)"
	@$(EXEC) pytest

fetch-sources: check-local-env ## Fetch official policy sources locally (requires network)
	@echo "[make] fetch-sources: using local .venv via uv run --no-sync"
	@uv run --no-sync python scripts/fetch_sources.py

run: ## Start the app on 127.0.0.1:8000 (container if Docker Compose is available, else local)
	@if [ -n "$(COMPOSE)" ]; then \
	    echo "[make] run: $(COMPOSE) up --build"; \
	    $(COMPOSE) up --build; \
	else \
	    if [ ! -x .venv/bin/python ]; then \
	        echo "error: local .venv not found. Run: uv venv .venv && uv pip install -r requirements.txt" >&2; \
	        exit 1; \
	    fi; \
	    echo "[make] run: Docker Compose unavailable; starting local .venv via uv run --no-sync"; \
	    uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000; \
	fi
