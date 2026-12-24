# polyDae

**One-liner:** A local-first, auditable eligibility copilot for MSME/startup schemes: curated, versioned policy documents plus authored JSON rules decide **eligible / ineligible / needs review**, while a small local LLM only normalizes an applicant note into proposed facts for per-fact human review.

> **Disclaimer (v2026-12-23):** Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying.

![12-second polyDae demo: synthetic case note, local LLM fact proposals with per-fact human acceptance, rule trace with verified policy citation, and decision/audit view. Synthetic demo data only. Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying.](docs/demo.gif)

**Demo media (synthetic data only):** [12-second GIF](docs/demo.gif) · [2:19 narrated demo](docs/demo.mp4) ([captions](docs/demo.srt)) · [25-second `/brag` launch film](brag-output/brag.mp4) ([poster](brag-output/brag.jpg), [share copy](brag-output/share-copy.txt), [plan](brag-output/brag-plan.md)) · [3 route screenshots](docs/screenshots/) · [storyboard & capture notes](docs/DEMO.md). All media was captured from the committed prototype using synthetic demo cases; the normalization clip uses live local Ollama `qwen2.5:1.5b` on a temporary seeded data directory.

polyDae v0.1.0 is a working prototype built for the two live schemes **PMEGP** and **Stand-Up India (SUI)**, with an archived, read-only **SISFS** tab (closed; no decisions). It is **not** an official determination tool, **not** government-endorsed, and **not** DPDP compliant. It assumes a **single trusted local user** (no accounts, authentication, or RBAC; loopback/Host/CSRF controls are defense-in-depth) — see [Security assumptions and trust boundary](#security-assumptions-and-trust-boundary-v01).

## What it is and why local-first

polyDae separates three things that eligibility tools often blur together:

1. **Policy** — curated policy excerpts stored locally with source URL, license, version, page/offset locators, and hash metadata. Rules are authored and versioned JSON; they are never generated or mutated from uploaded or untrusted text.
2. **Applicant facts** — structured, versioned fields from a form or from a free-text note. A local LLM may *propose* normalized field values, but each proposed fact is accepted, edited, or rejected by a human. Facts never carry a policy citation or a verified badge.
3. **Decision** — a deterministic, reproducible judgment from accepted facts and the active rule set, with per-rule traces, missing fields, a policy-citation snapshot, rule/source versions, an as-of date, and an immutable audit record.

Local-first matters here because applicant notes can contain sensitive information and because public-sector scheme rules are volatile:

- **Local-only data path, not a compliance guarantee:** HTTP, notes, facts, decisions, and the SQLite database stay on the local host, with loopback-only binding; there is no hosted LLM API, telemetry, or non-loopback outbound HTTP, and the host Ollama instance is restricted to loopback. Data is unencrypted at rest for a single trusted local user; profile deletion is not full erasure (see [Limitations and non-goals](#limitations-and-non-goals-v01)).
- **Reproducibility:** policy documents, rule JSON, engine version, rule set version, and disclaimer version are snapshotted into decisions and the evaluation report.
- **Auditability:** decisions, overrides, and audit events are append-only at the SQLite trigger level, and the decision payload is bound into a hash chain.
- **Offline field use:** after one-time setup, the app and evaluation run without external network access; the small `qwen2.5:1.5b` model is local.

**Design themes:** structured extraction, explainable/responsible AI, and neurosymbolic propose-then-decide applied to a real policy workflow. It is a prototype, not an official determination tool.

## Security assumptions and trust boundary (v0.1)

- **Single trusted local user; no authentication or authorization.** There are no user accounts, login, API keys, roles, or RBAC. Every local browser/API client is treated as the same trusted operator.
- **Host trust assumption.** The local OS account/session, host filesystem, Python environment, `.env`, SQLite database, Docker daemon (if used), and host Ollama service/model are trusted. SQLite and stored notes/documents are unencrypted at rest under `./data` (`0700` directories, `0600` files); anyone with access to that local account, root, or the host disk can read or modify them. Host Ollama (loopback) receives applicant note text when normalization is requested.
- **Loopback binding and request checks are defense-in-depth, not isolation.** Uvicorn binds `127.0.0.1:8000`; Host allowlist, same-origin `Origin`/`Sec-Fetch-Site`, CSRF tokens (default value is a non-secret local value rendered in forms/meta tags), CSP/nosniff/no-referrer headers, and disabled `/docs`/`/redoc`/`/openapi.json` reduce network and cross-origin browser exposure. They do not provide multi-user isolation, authentication, or protection against other local processes/users or root.

## Demo status (honest snapshot)

- **Working prototype** with a fixed synthetic seed, three UI views, JSON API, tests, and an evaluation harness. The committed evaluation was generated locally with **Ollama 0.40.25 + `qwen2.5:1.5b` on GPU** (2026-12-23T18:41:10Z); the Docker Compose image was built and tested separately on 2026-12-24. Seed profiles/facts/outcomes are fixed, but generated decision/override IDs, live runtime timestamps, and dependent hashes vary across runs (see [`docs/EVAL.md`](docs/EVAL.md) and [Limitations and non-goals](#limitations-and-non-goals-v01)).
- **Policy text is curated synthetic demo material.** `sources/demo/pmegp.txt` and `sources/demo/stand-up-india.txt` are short, clearly labelled curated synthetic excerpts authored for offline testing, not official PDFs or a redistributed government corpus. Their headings, hashes, and rule citation spans are recorded in [`docs/SOURCES.md`](docs/SOURCES.md); the official source URLs are recorded for curator verification only.
- **LLM evaluation is now live and modest.** `eval/report.md` records `LLM status: **available**`: E2 LLM normalization achieved **231/287 fields exact (80.5%)** and **22/30 schema-valid jobs (73.3%)** (8 repairs observed; 56 missing fields, 118 extra fields); E3 auto-accept LLM reached exact outcome **19/30 (63.3%)** with **3/30 terminal errors (10.0%, Wilson 95% CI [0.0346, 0.2562])**. The regex baseline was stronger on this small synthetic set. No LLM numbers were invented; results are reported honestly with their limits.
- **Normalization job lifecycle:** `POST /api/v1/profiles/{id}/extract` performs an Ollama preflight, stores the note with retention metadata, and returns a queued `extract_note` job. The worker entry point is `app.services.jobs.run_job(job_id)` (exercised by tests); v0.1 does **not** automatically schedule queued jobs from the web process. See [Limitations and non-goals](#limitations-and-non-goals-v01).
- **The 30-input evaluation is directional, not a model-accuracy or legal-validation claim.** It uses synthetic data, a single disclosed annotator, 3 adversarial smoke fixtures, and a regex baseline; see [`docs/EVAL.md`](docs/EVAL.md) and the committed report.
- **Docker Compose path was exercised.** On 2026-12-24 with Docker Engine 29.10.2 and Compose v5.8.1, `docker compose build` built `polydae-api:local` (image ID `sha256:f41b32afd4ea3c3bd96ed3126089da774cf25e5f721982d6720d1f5fae6cd430`), `docker compose run --rm api pytest -q` passed **305 tests**, and `docker compose up` served `/review-queue` (200) with `/api/v1/health` reporting `ok` (DB + GPU Ollama). The Compose build uses `network: host` because this host's Docker bridge cannot create veth pairs. See [`docs/BUILD_LOCK.md`](docs/BUILD_LOCK.md).
- **Demo media is available (2026-12-24, synthetic data).** A 12-second GIF (`docs/demo.gif`), a 2:18.9 narrated demo (`docs/demo.mp4` with embedded `mov_text` subtitles and `docs/demo.srt`), a 25-second `/brag` launch film (`brag-output/brag.mp4` + poster `brag-output/brag.jpg`, HyperFrames composition and share copy), and three route screenshots (`docs/screenshots/`) are documented in [`docs/DEMO.md`](docs/DEMO.md) and [`brag-output/brag-plan.md`](brag-output/brag-plan.md). The normalization clip uses live local Ollama 0.40.25 + `qwen2.5:1.5b` on a temporary seeded data directory; no real PII is used. The `/brag` film uses bundled CC BY 4.0 music and CC0 SFX; credits are in [`brag-output/CREDITS.md`](brag-output/CREDITS.md). Voiceover in the longer demo was synthesized at authoring time with Edge TTS (not an app runtime dependency; no runtime outbound network). Captions, end cards, and share copy include the exact disclaimer.

## Demo screenshots (synthetic seed)

| Review queue | Case workspace | Decision & audit |
| --- | --- | --- |
| [![Review queue screenshot with synthetic cases SYN-CASE-01/02/03 and the new synthetic case form](docs/screenshots/01-review-queue.png)](docs/screenshots/01-review-queue.png) | [![Case workspace screenshot for SYN-CASE-01 showing applicant note, per-fact review, and decision preview](docs/screenshots/02-case-workspace.png)](docs/screenshots/02-case-workspace.png) | [![Decision and audit screenshot showing rule trace, policy citations, and decision record](docs/screenshots/03-decision-audit.png)](docs/screenshots/03-decision-audit.png) |

*Synthetic demo data only. Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying.*

## Architecture

```mermaid
flowchart LR
  B["Browser<br/>127.0.0.1:8000"] --> W["FastAPI<br/>UI + /api/v1"]
  W --> SEC["Host / Origin / CSRF checks<br/>CSP & security headers"]
  SEC --> S["PolicyService<br/>profiles, facts, decisions,<br/>overrides, review queue"]
  S --> R["Pure Python rule engine<br/>strong-Kleene 3-valued"]
  R --> RJ["Authored rules JSON<br/>rules/ pmegp + stand-up-india"]
  S --> DB[("SQLite + FTS5 + WAL<br/>./data (0700)")]
  S --> A["Audit hash chain<br/>immutable triggers"]
  S --> J["extract_note jobs<br/>run_job worker (explicit)"]
  J --> X["Strict note normalization<br/>schema + Pydantic + 1 repair"]
  X --> O["Host Ollama<br/>127.0.0.1:11434<br/>qwen2.5:1.5b"]
  I["Curated synthetic demo excerpts<br/>sources/demo + manifest"] --> DB
  I --> V["Policy citation verifier<br/>page/offset/quote_hash + 90d TTL"]
  V --> R
  B -. "loopback only; no outbound from app" .-> N["No external network at runtime"]
```

More detail — module boundaries, data flows, security controls, audit hash construction, and the job lifecycle — is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Features

- **Authored, versioned rule DSL with strong-Kleene evaluation.** Rules live in `rules/<scheme>/*.json` with `policy_refs`, effect (`eligibility`/`informational`), status, effective/valid dates, and a typed AST of `all`, `any`, `not`, `when`, and `criterion` nodes. Evaluation is three-valued (`PASS`/`FAIL`/`UNKNOWN`); missing required facts become `UNKNOWN`, judgement-heavy `FAIL`s are coerced to `UNKNOWN`, and informational rules are excluded from outcome aggregation. The engine is pure and deterministic, with an import guard that keeps `app/rules` free of web/DB/network dependencies. See [`docs/RULES.md`](docs/RULES.md).
- **Deterministic decisions and gates.** Top-level aggregation is any eligibility `FAIL` → `ineligible`; else any eligibility `UNKNOWN` → `needs_review`; else `eligible`. Zero accepted facts therefore yields `needs_review`, never a terminal outcome. Decisions enforce the closed-scheme gate (`409 scheme_closed` for SISFS decisions, extraction, and fact writes) and source/rule validity (`422 stale_source` when outside the rule validity window or the 90-day source TTL). A second extraction request while an `extract_note` job is queued/running returns `409 conflict` (detail `extraction_in_progress`).
- **Local LLM note normalization with per-fact human review.** A free-text note is treated as untrusted data in a delimited prompt. The local Ollama client uses `qwen2.5:1.5b` at temperature 0 with a JSON-schema-constrained response, strict Pydantic validation, and at most one repair request. Proposals carry `llm` provenance and no citation; each fact must be accepted, edited, or rejected individually via ETag-protected endpoints (no bulk accept, no auto-accept). Editing an accepted LLM fact creates a new manual version that supersedes the old one and has no verified badge. Notes are stored separately with 30-day retention and are never logged or audited.
- **Policy-only citations, never fact evidence.** Rule definitions carry `policy_refs` (doc id/version, page, paragraph, character offsets, quote hash). Before preview/decision, each ref is verified verbatim against the stored approved document version and TTL; decisions snapshot the verified citations. The UI displays citations on the **rule**, with the exact badge **“policy quote matched verbatim; threshold manually reviewed”**. Facts never receive citations or that badge.
- **Immutable decisions, overrides, and audit hash chain.** `decisions`, `overrides`, and `audit_events` are protected by SQLite triggers that reject `UPDATE`/`DELETE`. `decision.created` audit events bind the decision payload hash; `event_hash` chains `prev_hash` with canonical JSON of the event. `verify_chain` checks sequence contiguity, linkage, recomputed event hashes, and decision payload binding. Overrides are append-only: `confirm` and `request_review` append a disposition; `set_outcome` creates a new linked decision. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).
- **Three primary UI views (server-rendered Jinja2 + vanilla JS/CSS, no CDN).** Case workspace `/cases/{profile_id}` (note → proposed facts → per-fact review → decision preview/action), decision and audit `/decisions/{decision_id}` (rule trace, policy-citation snapshot, input-fact refs, override history, audit chain and limitation), and review queue `/review-queue` (filter, cursor pagination, new synthetic case). The archived SISFS case view is read-only at both UI and API layers (facts and profile metadata readable; extraction, decision, and fact mutations return `409 scheme_closed`). Exact disclaimer is rendered persistently in the layout.
- **Security and privacy controls.** Loopback-only binding; Host allowlist; same-origin `Origin`/`Sec-Fetch-Site` and CSRF checks on mutating requests (API `X-POLYDAE-CSRF` header or HTML form `csrf_token`, constant-time UTF-8 byte comparison; malformed/non-ASCII tokens return `403 csrf_failed`); no CORS; CSP (`default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on dynamic (non-static) responses; `/docs`, `/redoc`, `/openapi.json` disabled; Jinja autoescape with no unsafe filter on untrusted data; vanilla JS uses `textContent`; PDF/text ingestion limits and fail-closed active-content rejection (20 MiB default cap, 200 pages, 1,000,000 chars, 30 s parse; rejects encrypted PDFs and JavaScript/`JS`/launch/`OpenAction`/`AA`/`SubmitForm`/`ImportData`/`GoToE`/`URI`/embedded-file markers; scanner failure rejects as `invalid_pdf`); early request-body cap (`max_upload_bytes + 1 MiB` → `413 upload_too_large`) and bounded upload reads; document JSON omits internal `stored_path`; `source_url` is metadata only and never fetched; sanitized RFC 9457 problem responses and logs (no note text, quotes, raw values, or rejection reasons); data directory `0700`, DB/files `0600`, `secure_delete=ON`; SISFS/closed schemes are read-only at UI and API (`409 scheme_closed` on extraction, decisions, and fact writes); `run_job` re-checks that the profile and job remain active before inserting facts, and enforces the configured prompt-token budget before calling Ollama. **Profile deletion is not full erasure** (see limitations). `tests/test_injection_fixtures.py` covers 4 injection/security smoke fixtures (prompt-injection no rule mutation/auto-accept, malicious PDF/text rejection, citation tampering rejection, no outbound network), plus `tests/test_pii_canaries.py` and `tests/test_bugfix_regressions.py` regression tests — smoke/regression checks only, not an injection-proof guarantee.
- **Fixed synthetic seed and offline evaluation.** `make seed` resets `./data` and creates fixed synthetic profiles/facts/outcomes, ingested demo excerpts, a persisted decision, an override, and a verified audit chain. Generated decision/override IDs, live runtime timestamps, and dependent payload/audit hashes vary across runs; seeded timestamps are fixed by the seed script. `make eval` runs E1 rule/gold consistency, E2 normalization (regex and, when available, local LLM), E3 end-to-end policies, citation coverage, retrieval recall@5, coverage matrix, and latency/RSS, writing `eval/report.json` and `eval/report.md`; timings/RSS vary naturally.

## Quickstart

### Prerequisites

- **Python ≥ 3.11** and **`uv`** for the local path. The development environment used CPython 3.14.10 and `uv 0.13.16`; the Docker image uses Python 3.11.
- **Docker Engine + Compose v2** only for the containerized path. Verified with Docker Engine 29.10.2 and Compose v5.8.1; membership in the `docker` group is effectively root-equivalent.
- **Host Ollama** reachable at `http://127.0.0.1:11434` with the default model **`qwen2.5:1.5b`** pulled (Apache-2.0) for note normalization. Verified with Ollama 0.40.25 (model digest `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`). Ollama is optional for deterministic decisions and seed data: when it is absent, `/api/v1/health` reports degraded, extraction preflight returns `503 llm_unavailable`, and evaluation marks LLM rows skipped/unavailable rather than fabricating numbers.
- **No hosted LLM API or runtime outbound network** is used. One-time package install, image build, model pull, and the optional curator source fetch need network access.
- Copy the local environment file: `cp .env.example .env` (gitignored). Keep loopback hosts (`127.0.0.1:8000`, `localhost:8000`) and Ollama on `127.0.0.1:11434`.

### Local `uv` path

```bash
cp .env.example .env
uv venv .venv
uv pip install -r requirements.txt
# Optional until note normalization is needed:
ollama pull qwen2.5:1.5b

make setup        # prints toolchain/prerequisite diagnostics and exact fixes
make seed         # fixed synthetic seed in ./data (resets data dir; IDs/hashes vary)
make eval         # regenerates eval/report.json and eval/report.md
make test         # pytest
make run          # serves http://127.0.0.1:8000 via local .venv when Compose is unavailable
```

`make setup` checks `.venv`, `uv`, `python3`, Docker + Compose, `.env`, `data/`, Ollama reachability and `qwen2.5:1.5b` presence, and whether `scripts/fetch_sources.py` exists; it prints remediation hints for missing items. `make seed`, `make eval`, and `make test` automatically prefer `docker compose run --rm api ...` when Docker Compose is available, and otherwise run `uv run --no-sync ...` from `.venv`. `make run` runs `docker compose up --build` when Compose is available, otherwise local `uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000`.

Policy sources: the seed and evaluation use the committed curated synthetic excerpts under `sources/demo/`. `make fetch-sources` is an **optional curator-only** network download of the manifest’s official URLs into gitignored `sources/official/` with `FETCH_LOCK.json`; it is not required for seed/eval and the app runtime never fetches URLs.

### Docker Compose path (prerequisites required)

```bash
# One-time, with Docker Engine + Compose v2 installed and host Ollama running:
cp .env.example .env
ollama pull qwen2.5:1.5b
export UID="$(id -u)" GID="$(id -g)"   # optional; defaults are 1000:1000
docker compose build --pull
docker compose up --no-build            # http://127.0.0.1:8000

# Make targets when Compose is available:
make setup       # host checks/diagnostics
make seed        # docker compose run --rm api python scripts/seed.py
make eval        # docker compose run --rm api python eval/run_eval.py
make test        # docker compose run --rm api pytest
make run         # docker compose up --build
```

The Compose service uses `network_mode: host` with no `ports:` mapping, builds with `network: host` (needed on hosts where Docker bridge veth creation is unsupported), binds the app to `127.0.0.1:8000`, mounts `./data:/app/data`, reads `.env` while overriding container-absolute data/rules/schemes/templates/static paths, and runs as `${UID:-1000}:${GID:-1000}`. For an offline proof after the image and model are local, disable external network and start with `docker compose up --no-build`; `ss -ltn` should show only loopback listeners (`127.0.0.1:8000` and host Ollama on `127.0.0.1:11434`). **Verified on 2026-12-24: build, in-container `pytest` (305 passed), seed, and `up` smoke all succeeded.**

### Applying a decision in the UI

1. Open `http://127.0.0.1:8000/` (redirects to `/review-queue`), or create a new synthetic case (`SYN-...` label only; no real PII).
2. In `/cases/{profile_id}`, review `llm`-provenance fact proposals and accept, edit, or reject **each fact individually**, or add a manual fact. The decision preview updates from accepted facts; citations appear on rules only.
3. Click **Make decision** to persist an immutable decision, then open `/decisions/{decision_id}` for the rule trace, policy-citation snapshot, input-fact references, overrides, and audit hash chain.
4. `/review-queue` lists `open`, `in_review`, and `resolved` cases with status filters and cursor pagination.

## API summary (`/api/v1`, loopback only)

All JSON routes are under `/api/v1`. Errors use RFC 9457 `application/problem+json` (`type`, `title`, `status`, `detail`, `instance`, `code`) with sanitized details. Mutable resources use strong ETags (`If-Match` required for mutation; `If-None-Match` → `304` on GET). Decision and override creation require an `Idempotency-Key` header (24-hour scope with request-hash conflict detection). Mutating requests require the Host allowlist, same-origin `Origin`/`Sec-Fetch-Site`, and `X-POLYDAE-CSRF` (or a form `csrf_token` for HTML posts). `/docs`, `/redoc`, and `/openapi.json` are disabled.

| Area | Method and path | Notes |
| --- | --- | --- |
| Health | `GET /api/v1/health` | DB + Ollama reachability/model/mode and version pins; `degraded` inside 200 response, never 503 |
| Schemes/rules | `GET /api/v1/schemes`, `GET /api/v1/rules` | Status metadata (including closed SISFS) and rule envelopes |
| Documents | `POST /api/v1/documents`, `GET /api/v1/documents`, `GET /api/v1/documents/{doc_id}`, `DELETE /api/v1/documents/{doc_id}` | Curator multipart policy PDF/text upload; bounded read + 202 job; public JSON omits internal `stored_path`; deletion blocked if cited by rules/decisions |
| Jobs | `GET /api/v1/jobs/{job_id}` | Status and sanitized `error_code`; no note text |
| Profiles | `POST /api/v1/profiles`, `GET /api/v1/profiles/{profile_id}`, `DELETE /api/v1/profiles/{profile_id}` | Profile metadata only; deletion removes notes/facts/jobs/queue item and tombstones the label, but decisions/overrides remain (hashes + override reasons; not full erasure) |
| Extraction | `POST /api/v1/profiles/{profile_id}/extract` | Ollama preflight → 202 `{job_id}`; `409 scheme_closed`, `409 conflict` if an `extract_note` job is already active, `422 stale_source`, `503 llm_unavailable`; worker is `run_job` |
| Facts | `GET /api/v1/profiles/{profile_id}/facts`, `GET /api/v1/profiles/{profile_id}/facts/{fact_id}`, `POST /api/v1/profiles/{profile_id}/facts/manual`, `POST /api/v1/profiles/{profile_id}/facts/{fact_id}/accept`, `POST /api/v1/profiles/{profile_id}/facts/{fact_id}/reject` | Per-fact operations only; `If-Match` ETags; edit creates a new manual version; no citation fields on facts; SISFS/closed-scheme fact writes return `409 scheme_closed` |
| Decisions | `POST /api/v1/profiles/{profile_id}/decisions`, `GET /api/v1/decisions/{decision_id}`, `GET /api/v1/decisions/{decision_id}/audit` | `Idempotency-Key`; immutable payload; audit view includes chain status and audit limitation |
| Overrides | `POST /api/v1/decisions/{decision_id}/overrides` | `Idempotency-Key`; actions `confirm`, `request_review`, `set_outcome` (creates linked decision); reason is retained on the append-only override row |
| Review queue | `GET /api/v1/review-queue?status=&cursor=&limit=` | `status` is `all` (default), `open`, `in_review`, or `resolved`; cursor pagination; limit 1–100 (default 20) |

HTML routes: `GET /` → `303 /review-queue`; `GET /review-queue`; `GET /cases/{profile_id}`; `GET /decisions/{decision_id}`; form POSTs for case creation, extraction, manual/accept/reject facts, decisions, and overrides (PRG redirects, hidden `csrf_token`). SISFS/closed cases render read-only (no extraction/fact/decision forms; API writes return `409 scheme_closed`). Full contract details are in [`docs/IMPLEMENTATION_CONTRACT.md`](docs/IMPLEMENTATION_CONTRACT.md) and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Evaluation snapshot

Copied from the committed [`eval/report.md`](eval/report.md) (generated `2026-12-23T18:41:10Z`); `uv run --no-sync python scripts/check_report.py` reconciles these rows against `eval/report.json`.

LLM status: **available**

Gold set: 20 core synthetic profiles (8 eligible, 6 ineligible including 2 near-threshold, 3 needs_review missing/conflicting/stale, 3 adversarial) + 10 paraphrase notes = 30 inputs. Single annotator (disclosed), synthetic labels only, no real PII, labels frozen 2026-12-23. All thresholds are report-only. n=30 is directional; this is not model accuracy or legal validation.

| Metric | Observed |
| --- | --- |
| E1 consistency mismatches | 0 / 30 (0.0%) |
| E2 regex field exact match | 287 / 287 (100.0%) |
| E2 regex schema validity | 30 / 30 (100.0%) |
| E2 LLM field exact match | 231 / 287 (80.5%) |
| E2 LLM schema validity | 22 / 30 (73.3%) |
| E3 oracle-accepted exact outcome | 30 / 30 (100.0%) |
| E3 oracle-accepted terminal errors | 0 / 30 (0.0%) |
| E3 auto-accept regex exact outcome | 29 / 30 (96.7%) |
| E3 auto-accept regex terminal errors | 1 / 30 (3.3%) |
| E3 auto-accept regex terminal error Wilson 95% CI | [0.0059, 0.1667] (n=30 directional) |
| E3 auto-accept LLM exact outcome | 19 / 30 (63.3%) |
| E3 auto-accept LLM terminal errors | 3 / 30 (10.0%) |
| Needs-review precision (oracle) | 4 / 4 (100.0%) |
| Over-abstention (oracle) | 0 / 24 (0.0%) |
| Needs-review precision (auto-accept regex) | 3 / 3 (100.0%) |
| Over-abstention (auto-accept regex) | 0 / 24 (0.0%) |
| Policy citation coverage | 9 / 9 (100.0%) |
| Retrieval recall@5 | 9 / 9 (100.0%) |
| Paraphrase agreement (oracle) | 10 / 10 (100.0%) |
| Paraphrase agreement (auto-accept regex) | 10 / 10 (100.0%) |

Wilson note: observed auto-accept regex terminal errors = 1/30; Wilson 95% CI [0.0059, 0.1667]. At n=30, even 0/30 has a 95% Wilson upper bound of about 11.4%; do not claim zero terminal errors by construction.

**Caveats:** n=30 synthetic inputs is directional only; single annotator; paraphrases are not independent human annotations; at most one quantized local model (`qwen2.5:1.5b`) on one laptop (Ollama 0.40.25, GPU mode, 8 repairs observed); LLM rows are skipped/unavailable when Ollama/model is absent and are never fabricated; adversarial/prompt-injection fixtures are a small smoke set; policy citations prove verbatim location and hash match against curated demo excerpts plus manual threshold review, not legal correctness; applicant facts have no citations; retrieval recall@5 is trivially 1.0 because demo excerpts fit one chunk per page; not compliance or legal validation. Method details and the coverage matrix are in [`docs/EVAL.md`](docs/EVAL.md).

## Repository layout

```text
polydae/
  README.md  plan.md  LICENSE  THIRD_PARTY_NOTICES  Makefile  Dockerfile  .dockerignore
  docker-compose.yml  requirements.txt  pyproject.toml  .env.example  .gitignore
  app/
    main.py  config.py
    api/            v1.py (JSON API), web.py (HTML routes/forms), security.py, errors.py
    domain/         models.py (Pydantic models, FACT_FIELDS, constants), errors.py
    rules/          dsl.py, engine.py, loader.py (pure; no web/DB/network imports)
    ingestion/      pdf.py, chunker.py, pipeline.py, verify.py, retrieval.py
    extraction/     prompt.py, client.py (loopback Ollama), normalize.py
    services/       policy.py, jobs.py, health.py
    db/             connection.py, repository.py, migrations/0001_init.sql
    audit/          chain.py
  rules/pmegp/R01.json..R06.json  rules/stand-up-india/R07.json..R09.json
  schemes/          pmegp.json, stand-up-india.json, sisfs.json (closed)
  sources/          manifest.json, demo/pmegp.txt, demo/stand-up-india.txt
  web/              templates/{base,case,decision,review_queue,error}.html
                    static/js/app.js, static/css/app.css
  eval/             gold/gold.json, run_eval.py, report.json, report.md, report.schema.json
  tests/            18 test files (engine, truth tables, rules loader, citation, DB, audit,
                    API contract, security, ingestion/PDF, extraction, jobs, web/XSS,
                    e2e flow, injection fixtures, PII canaries, public assets,
                    bugfix regressions)
  scripts/          seed.py, fetch_sources.py, check_sources.py, check_report.py,
                    check_secrets.py, verify_audit.py
  docs/             IMPLEMENTATION_CONTRACT.md, ARCHITECTURE.md, RULES.md, EVAL.md,
                    SOURCES.md, LINKEDIN.md, BUILD_LOCK.md, DEMO.md, demo.gif, demo.mp4,
                    demo.srt, screenshots/{01-review-queue,02-case-workspace,03-decision-audit}.png
  data/             gitignored runtime DB/uploads/quarantine (0700/0600)
```

**Seed inventory (`make seed`):** 2 curated synthetic demo policy documents (`pmegp-guidelines-2023-12-07`, `stand-up-india-guidelines`), 3 scheme records (PMEGP active, SUI active, SISFS closed/read-only), 9 rules (8 eligibility + R05 informational), 3 synthetic cases `SYN-CASE-01` (PMEGP, open), `SYN-CASE-02` (SUI, in_review), `SYN-CASE-03` (PMEGP, resolved with one persisted decision and a confirm override), plus notes and proposed `llm`-provenance sample facts. No Ollama call is needed to seed. The evaluation gold set has 20 core + 10 paraphrase = 30 synthetic inputs and 3 adversarial classes.

## Limitations and non-goals (v0.1)

- **Not official, legal, financial, or compliance advice; single trusted local user.** polyDae is decision support only; it is **not DPDP compliant**; no government logos or endorsement; no submission to any government portal. There is **no authentication, accounts, or RBAC**, and the host/Ollama/filesystem are trusted. Loopback binding, Host/Origin/CSRF checks, and CSP are defense-in-depth, not multi-user isolation or a security boundary against other local processes/users or root.
- **Privacy/deletion limitation (not full erasure).** Profile deletion removes notes, facts, jobs, and the queue item and tombstones `synthetic_label` to `[deleted]`. Decisions and overrides are append-only and remain: decisions retain input fact references with `value_hash` (SHA-256 of canonical value; low-entropy values such as booleans, enums, and small integers are guessable), rule outcomes, and citation snapshots; overrides retain their free-text `reason`; audit events and 24-hour idempotency records also remain. Deletion therefore does not erase all applicant-derived data or backups/WAL/host copies; do not use with real PII or as a DPDP-compliant system.
- **Policy corpus is curated synthetic demo material, not official text.** The two demo excerpts are short and derived from the approved plan scope; rule thresholds and status need source re-verification against official documents before publication. Scheme wording, status, and thresholds can change. State variations, special-category/negative-list nuances, and the SUI “margin 15%” open item are not fully encoded (see [`docs/RULES.md`](docs/RULES.md)).
- **Small directional evaluation with a weak live LLM baseline.** n=30, single annotator, synthetic paraphrases, one quantized model on one laptop. The committed report has **LLM status available**: E2 LLM field exact match 231/287 (80.5%), schema validity 22/30 (73.3%), 8 repairs, 56 missing and 118 extra fields; E3 auto-accept LLM exact outcome 19/30 (63.3%), terminal errors 3/30 (10.0%, Wilson 95% CI [0.0346, 0.2562]). The regex baseline (287/287 fields, 29/30 auto-accept exact) outperformed the live 1.5B model on this synthetic set. Neither result is model accuracy or legal validation; adversarial/prompt-injection coverage is a 3-class gold smoke set plus 4 injection/security fixtures, not a comprehensive red-team; do not describe the system as injection-proof.
- **Seed determinism is partial.** Seed profiles, facts, demo documents, and outcomes are fixed, but generated decision/override IDs are random, live runtime timestamps come from the local clock, and dependent payload/audit hashes vary; seeded timestamps are fixed by the seed script. Don't claim byte-identical seeded databases or hashes.
- **Citations are integrity evidence, not legal correctness.** Policy citations prove verbatim location and hash match in the stored curated document version plus manual threshold review; they do not prove legal correctness or official policy status. Applicant facts never have citations and are accepted/rejected by a human or an explicit evaluation policy.
- **Normalization worker is explicit.** The web process queues `extract_note` jobs after preflight; `run_job` is not auto-scheduled in v0.1. A concurrent active extraction is rejected (`409 conflict`), and `run_job` re-checks profile/job state before inserting facts. The UI has no bulk-accept action and no auto-accept path.
- **Audit scope.** The hash chain **detects local row edits unless the chain is recomputed; there is no external anchor; it is not tamper-proof against local root.** Timestamps are UTC but come from the local clock and are not trusted time.
- **Scope cuts:** only PMEGP and SUI decisions; SISFS is archived/closed (read-only at UI/API: no decisions, extraction, or fact writes, `409 scheme_closed`). No DPIIT Recognition (v0.2), CGTMSE, MUDRA, OCR, multi-user auth/RBAC, public hosting, hosted LLM API at runtime, telemetry, fine-tuning, vector DB, FastEmbed, cold second annotation, or PDF JavaScript/actions/embedded files. Demo screenshots, 12s GIF, and 2:18.9 video are produced in [`docs/DEMO.md`](docs/DEMO.md) from synthetic demo data.
- **Deployment/tooling gaps and accepted prototype limitations:** The Docker Compose path was verified locally on 2026-12-24 (Docker Engine 29.10.2, Compose v5.8.1, image ID `sha256:f41b32afd4ea3c3bd96ed3126089da774cf25e5f721982d6720d1f5fae6cd430`; 305 tests passed in-container; `/api/v1/health` reported `ok` with DB + GPU Ollama). The committed evaluation was generated locally with CPython 3.14.10 and live Ollama 0.40.25 + `qwen2.5:1.5b` (digest `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`); Docker image Python is 3.11 and its container test run is separate from the report env. Optional version/digest pin env vars remain unset (`null` in the report). There is no hash-pinned `requirements.lock`; direct packages are exact-pinned in both `requirements.txt` and `pyproject.toml`, transitive dependency versions resolve at install time, and no dependency CVE scan has been run. See [`docs/BUILD_LOCK.md`](docs/BUILD_LOCK.md).

## License

- Project code and documentation are licensed under the **GNU General Public License v2.0 or later** (`GPL-2.0-or-later`); see [`LICENSE`](LICENSE). The "or later" option is used because the runtime depends on `python-multipart` (Apache-2.0), which is compatible with GPLv3 but not GPLv2-only; remove/replace any Apache-2.0 dependency if a strict GPL-2.0-only distribution is required.
- Third-party Python package notices and external service/model information are in [`THIRD_PARTY_NOTICES`](THIRD_PARTY_NOTICES); demo-media credits (CC BY 4.0 music, CC0 SFX, OFL font, GSAP, /brag skill) are in [`brag-output/CREDITS.md`](brag-output/CREDITS.md).
- Official scheme documents are **not redistributed** in this repository; official URLs and the provenance/license of curated synthetic demo excerpts are recorded in [`docs/SOURCES.md`](docs/SOURCES.md). `qwen2.5:1.5b` (Apache-2.0) and Ollama are external prerequisites and are not vendored.
