# Build lock and environment pins — polyDae v0.1

This file records the exact versions, base image digest, model pin, verification results, and known environment gaps/limitations for the committed snapshot. Policy/source version **2026-12-23**; committed evaluation report generated **2026-12-23T18:41:10Z** with live Ollama; Docker Compose verification ran **2026-12-24**.

## Application/version pins

| Item | Value | Source |
| --- | --- | --- |
| Project | `polydae` **0.1.0** | `pyproject.toml`, `app/main.py` |
| Project license | `GPL-2.0-or-later` | `LICENSE`, `pyproject.toml` |
| Engine version | `0.1` | `app/domain/models.py` / health pins |
| Rule set version | `2026.12.1` (all 9 rules) | `rules/**/*.json`, `eval/report.json` |
| Disclaimer version | `2026-12-23` | `app/domain/models.py` |
| Gold labels frozen | `2026-12-23` | `eval/gold/gold.json` |
| Gold SHA-256 | `0aaa7989c3a6447b29dd5a1f8683ec78a19edd4bb2e518d67f8ce087171a2bef` | `eval/report.json` |
| Manifest SHA-256 | `28dc281cb1b6b5e4897eb33d767075a4ad5106886978edd790e71dfb00cc9149` | `eval/report.json` |
| Model/prompt generation seed | `0` | `eval/report.json` |
| Prompt SHA-256 | `d257063caa247c1a19c20d5692934c89d920bd0ce7acc9fbca0c5edd5a1671c9` | `eval/report.json` |
| JSON schema SHA-256 | `12a5ba538adf79e53de32d5a71213e3b3af55bcaa9f2ce2aa875afa3073a9cc1` | `eval/report.json` |

> **Seed determinism:** `make seed` fixes synthetic profiles/facts/outcomes and seeded timestamps, but generated decision/override IDs are random (`secrets.token_hex`) and dependent payload/audit hashes vary between runs; live/API timestamps use the local UTC clock. The evaluation seed `0` is the model/prompt generation seed. See [`docs/EVAL.md`](EVAL.md#reproducing-and-reconciling).

## Python environment

| Context | Interpreter / tooling | Notes |
| --- | --- | --- |
| Local development / committed report | CPython **3.14.10**, `uv 0.13.16 (8787597ab 2026-12-15 x86_64-unknown-linux-gnu)`, `.venv` | `pyproject.toml` declares `requires-python >=3.11`; dev environment ran 3.14.10. Platform in report: `Linux-7.3.8-arch1-1-x86_64-with-glibc2.44` |
| Docker image | `python:3.11-slim` (Python 3.11) | Base image pinned by multi-arch OCI index digest in `Dockerfile`; built and tested with Docker Engine **29.10.2** / Compose **v5.8.1** on 2026-12-24 |
| Tests (local & container) | `pytest 9.2.0` | No network/Ollama required; tests use patched/mocked Ollama. **305 passed** locally and inside the `api` container |

**Dependency pins** (exact direct pins in both `requirements.txt` and `pyproject.toml`; Docker installs from `requirements.txt`):

| Package | Pin | License (THIRD_PARTY_NOTICES) |
| --- | --- | --- |
| `fastapi` | `0.168.4` | MIT |
| `uvicorn[standard]` | `0.58.0` | BSD-3-Clause (extra packages have their own licenses) |
| `pydantic` | `2.14.4` | MIT |
| `jinja2` | `3.1.6` | BSD-3-Clause |
| `python-multipart` | `0.0.37` | Apache-2.0 |
| `httpx` | `0.29.0` | BSD-3-Clause |
| `pypdf` | `7.4.2` | BSD-3-Clause |
| `pytest` | `9.2.0` | MIT |

**Dependency lockfile status (accepted prototype limitation):** there is **no** `requirements.lock` or hash-pinned transitive lockfile in this repository. Direct dependencies are exact-pinned in `requirements.txt` and `pyproject.toml`, but transitive dependency versions are resolved by pip/uv at install/build time (the committed report records installed versions for `fastapi 0.168.4`, `pydantic 2.14.4`, `httpx 0.29.0`, `pypdf 7.4.2`, `pytest 9.2.0`). Transitive pins are not locked and **no dependency/CVE vulnerability scan has been run**. This is accepted as a v0.1 prototype limitation rather than an unresolved release blocker; for production use, generate a hash-pinned lockfile and run dependency/CVE scanning first.

## Container image pin

| Item | Value |
| --- | --- |
| Base image | `python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf` |
| Digest source | `Dockerfile` comment: multi-arch OCI index digest resolved from Docker Hub on 2026-12-23 |
| Compose image name | `polydae-api:local` (`docker-compose.yml`; built locally, not a registry-pinned artifact) |
| Runtime user | `${UID:-1000}:${GID:-1000}` (Dockerfile creates `polydae` user with build args; Compose passes host UID/GID) |
| Network / volumes | `network_mode: host`, no `ports:`, build `network: host`, `./data:/app/data`, `env_file: .env` plus container-absolute environment overrides for data/DB/rules/schemes/templates/static, command `uvicorn app.main:app --host 127.0.0.1 --port 8000` |
| Image contents | Dockerfile copies `app/`, `web/` (templates/static), `rules/`, `schemes/`, `scripts/`, `eval/`, `sources/`, `tests/`, plus `LICENSE`, `THIRD_PARTY_NOTICES`, `.env.example`, `.gitignore`, `README.md`, and `docs/`; `.dockerignore` excludes `.git`, `.venv`, `data/`, `.env*` (except `.env.example`), caches, `.agent-workspace`, `.worktrees`, `sources/official/`, and local files |
| Built image digest | **Built locally 2026-12-24** — `polydae-api:local` image ID `sha256:f41b32afd4ea3c3bd96ed3126089da774cf25e5f721982d6720d1f5fae6cd430`; `docker compose build` succeeded with `network: host`, `docker compose run --rm api pytest -q` passed **305 tests**, seed succeeded, `docker compose up` served `/review-queue` 200 and `/api/v1/health` `ok` (DB + GPU Ollama) |

## LLM / model pins

| Item | Value / status |
| --- | --- |
| Backend | Host **Ollama 0.40.25** at `http://127.0.0.1:11434` (loopback enforced by `app/config.py` and `OllamaClient`); reachable in GPU mode during the committed evaluation and Docker smoke |
| Default / only v0.1 eval model | `qwen2.5:1.5b` (**Apache License 2.0**, Q4_K_M, 986,061,892 bytes); `qwen2.5:3b` is non-default and not evaluated in v0.1 |
| Ollama version pin | Optional env `POLYDAE_OLLAMA_VERSION_PIN`; **unset/empty** → report `ollama_version_pin: null`; verified runtime version **0.40.25** (recorded in report preflight) |
| Model digest pin | Optional env `POLYDAE_MODEL_DIGEST_PIN`; **unset/empty** → report `model_digest_pin: null`; verified `qwen2.5:1.5b` digest **`65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`** |
| Request options | `temperature=0`, `seed=0`, `num_ctx=4096`, `keep_alive="10m"`, extract timeout `120 s`, health timeout `1 s`, JSON-schema-constrained `/api/chat`, max 1 repair; prompt-token budget `2500` checked in `run_job` and by the prompt builder |
| Committed report LLM status | `available` (Ollama 0.40.25, `qwen2.5:1.5b`, GPU mode, preflight reachable/model_present true); E2 LLM 231/287 fields exact (80.5%), 22/30 schema-valid (73.3%), 8 repairs; E3 auto-accept LLM 19/30 exact (63.3%), 3/30 terminal errors (10.0%, Wilson 95% CI [0.0346, 0.2562]) |

**Model/version pin note:** runtime Ollama version and model digest were verified and recorded in the report preflight and this file; the optional pin env vars remain unset (`null` in report). Set `POLYDAE_OLLAMA_VERSION_PIN=0.40.25` and `POLYDAE_MODEL_DIGEST_PIN=65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b` in `.env` if you want them echoed in `/api/v1/health` pins. The Docker image was built and tested separately on 2026-12-24.

## Runtime limits and defaults (v0.1)

Single trusted local user assumption: no accounts/authentication/RBAC; loopback/Host/Origin/CSRF checks are defense-in-depth, not multi-user isolation (see [`README.md`](../README.md) and [`docs/ARCHITECTURE.md`](ARCHITECTURE.md)).

| Setting | Default |
| --- | --- |
| Bind address / allowed hosts | `127.0.0.1:8000` / `127.0.0.1:8000,localhost:8000` |
| `POLYDAE_DATA_DIR` / `POLYDAE_DB_PATH` | `./data` (`0700`) / `./data/polydae.sqlite3` (`0600`) |
| Source TTL / note retention | `90` days / `30` days |
| Upload cap / early body cap / PDF pages / extracted chars / parse timeout | `20 MiB (20,971,520 bytes)` / `max_upload_bytes + 1 MiB` (`413 upload_too_large`) / `200` pages / `1,000,000` chars / `30 s` |
| Note cap / prompt token budget (whitespace estimate) | `4000` chars / `2500` tokens |
| Idempotency TTL | 24 hours (scoped to endpoint + profile/decision + key) |
| Health timeouts | DB `0.5 s`, Ollama `1.0 s` |

## Verification commands run in this workspace

Snapshot date: **2026-12-23 / 2026-12-24** (local Arch environment with Docker Engine 29.10.2, Compose v5.8.1, Ollama 0.40.25; repository pushed). Results below were observed after the verification/exposure fixes; earlier numbers in older snapshots are superseded.

| Command | Result |
| --- | --- |
| `uv run --no-sync pytest -q` | **305 passed, 1 warning** (Starlette/httpx `TestClient` deprecation warning). Includes 19 regression tests in `tests/test_bugfix_regressions.py`; `.env.example` and public assets tests pass. |
| `uv run --no-sync python eval/run_eval.py --normalizer ollama` | Exit 0; `llm_status: available` (Ollama 0.40.25, qwen2.5:1.5b, GPU); updated `eval/report.json`/`report.md` with live LLM rows: E2 LLM 231/287 fields (80.5%), 22/30 schema valid (73.3%); E3 auto-accept LLM 19/30 exact (63.3%), 3/30 terminal errors (10.0%, CI [0.0346, 0.2562]). Note `eval/run_eval.py` skips fact insertion for closed-scheme fixtures so SISFS gate is exercised correctly. |
| `uv run --no-sync python scripts/check_report.py` | Exit 0 after README update: `schema: OK`, `gold sha256: OK`, `report.md: OK (19 metric rows reconciled)`, `README.md: OK (19 metric rows reconciled)`, `check_report: OK` |
| `uv run --no-sync python scripts/check_sources.py` | `{"ok": true, "policy_refs": 9, "rules": 9, "schemes": 3, "sources": 2}` (exit 0) |
| `uv run --no-sync python scripts/check_secrets.py` | `{"findings": 0, "ok": true, "scanned": 103+}` (exit 0; count changes as files are added/removed) |
| `uv run --no-sync python scripts/seed.py` (temp data dir, run twice) | `audit_ok: true`, `audit_checked: 39`, 2 demo docs, 3 profiles, 1 `eligible` decision, queue open/in_review/resolved; decision IDs differed between runs (as expected; profiles/facts/outcomes fixed) |
| `make setup` | Diagnostics `[ok]` for `.venv` (Python 3.14.10), `uv`, `python3`, `data/` (`700`), `scripts/fetch_sources.py`; now Docker/Ollama accepted where installed; `[MISS]` only for `.env` if absent; exit 0 |
| `docker compose build` | Exit 0 (with build `network: host`; built `polydae-api:local` image ID `sha256:f41b32afd4ea3c3bd96ed3126089da774cf25e5f721982d6720d1f5fae6cd430`) |
| `docker compose run --rm api pytest -q` | Exit 0 — **305 passed, 1 warning** inside Python 3.11 container |
| `docker compose run --rm api python scripts/seed.py` + `docker compose up -d --no-build` smoke | Seed exit 0; `GET /review-queue` 200 (`polyDae` present); `GET /api/v1/health` 200 `status":"ok"` with DB ok and Host Ollama ok (GPU); `docker compose down` clean |

> Note: `scripts/check_secrets.py` scans tracked/untracked non-ignored text files; the count includes documentation and test files in the snapshot and can change as files are added. Re-run it after any edit and before publishing.

**Refresh checklist:** update `requirements.txt` and `pyproject.toml` together (they must stay in sync); for production, generate/verify a hash-pinned lockfile and run a dependency/CVE scan; rebuild the image after code changes and record its new image ID; keep Ollama version + model digest recorded when the runtime changes; run `make seed`, `make eval` (with live Ollama for LLM rows), `make test`, `scripts/check_report.py`, `scripts/check_sources.py`, `scripts/check_secrets.py`, and update this file plus the README evaluation table if numbers change.

Related docs: [`docs/EVAL.md`](EVAL.md), [`docs/SOURCES.md`](SOURCES.md), [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), [`README.md`](../README.md).
