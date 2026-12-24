# Architecture — polyDae v0.1

polyDae is a **modular monolith**: one FastAPI process serves server-rendered Jinja2 UI and a JSON API on loopback, backed by local SQLite (with FTS5 and triggers), a pure deterministic Python rule engine, a hash-chained audit log, and a loopback-only Ollama client. Applicant notes are untrusted input; rules and policy documents are curator-controlled data; decisions are immutable snapshots.

**Trust boundary (v0.1):** single trusted local user; no accounts, authentication, authorization, or RBAC. The host OS account/session, filesystem, Python environment, `.env`, SQLite database, Docker daemon (if used), and host Ollama service/model are trusted. Loopback binding, Host/Origin/CSRF checks, and browser hardening are defense-in-depth against network/cross-origin/browser abuse, not multi-user isolation or protection from other local processes/users or root. Notes, facts, and the DB are stored unencrypted under `./data` (`0700`/`0600`).

> **Disclaimer (v2026-12-23):** Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying.

## Component map

```mermaid
flowchart LR
  B["Browser<br/>127.0.0.1:8000"] --> M["SecurityMiddleware<br/>Host allowlist, Origin/Sec-Fetch-Site,<br/>CSRF, CSP/nosniff/no-referrer"]
  M --> W["FastAPI routes<br/>app/api/web.py (HTML)<br/>app/api/v1.py (/api/v1 JSON)"]
  W --> S["PolicyService<br/>app/services/policy.py<br/>transactions, ETags, idempotency"]
  S --> E["Rule engine + loader<br/>app/rules/{dsl,engine,loader}.py"]
  E --> RJ["rules/**/*.json<br/>schemes/*.json"]
  S --> DB[("SQLite + FTS5 + WAL<br/>app/db/ + migrations")]
  S --> AU["Audit chain<br/>app/audit/chain.py"]
  S --> JOBS["Extract worker<br/>app/services/jobs.py run_job"]
  JOBS --> EX["Normalization<br/>app/extraction/{prompt,client,normalize}.py"]
  EX --> OL["Host Ollama<br/>127.0.0.1:11434<br/>qwen2.5:1.5b"]
  ING["Ingestion + citation verifier<br/>app/ingestion/*"] --> DB
  ING --> E
  SRC["sources/manifest.json + demo excerpts<br/>(curated synthetic)"] --> ING
  WEB["web/templates + static/js, css"] --> W
```

There is no outbound network at app runtime: only loopback Ollama HTTP requests are made, and the Ollama base URL is validated to `127.0.0.1`/`localhost`. Official source URLs are metadata only; the app never fetches them.

### Modules and responsibilities

| Module | Responsibility |
| --- | --- |
| `app/main.py` | App factory, lifespan (`init_db`, rule/scheme load + `verify_rule_set`, `purge_expired`), middleware, routers, static mount, disabled `/docs`, `/redoc`, `/openapi.json` |
| `app/config.py` | Explicit environment/`.env` settings with loopback validation for Ollama and host allowlist parsing; no `pydantic-settings` dependency |
| `app/domain/models.py` | Strict Pydantic v2 domain/request models, 16 canonical `FACT_FIELDS` specs, validation/coercion, canonical JSON/SHA-256 helpers, constants (`DISCLAIMER`, `DISCLAIMER_VERSION`, `ENGINE_VERSION`, `AUDIT_LIMITATION`, `EDUCATION_RANK`) |
| `app/rules/` | Pure rule DSL (`dsl.py`), strong-Kleene engine (`engine.py`), loader/staleness checks (`loader.py`). Import guard forbids FastAPI/Starlette/SQLite/network/subprocess imports |
| `app/ingestion/` | PDF/text inspection controls (`pdf.py`), page-bounded chunker (`chunker.py`), FTS5 retrieval (`retrieval.py`), verbatim citation verification (`verify.py`), ingestion pipeline (`pipeline.py`) |
| `app/extraction/` | System prompt + JSON schema (`prompt.py`), loopback-only Ollama client (`client.py`), strict normalization with one repair cap (`normalize.py`) |
| `app/services/` | `PolicyService` transactions and application logic (`policy.py`), explicit extraction worker (`jobs.py`), health probes (`health.py`) |
| `app/db/` | Connection pragmas, transaction helper, SQLite migrations, corruption quarantine (`connection.py`); repositories (`repository.py`); schema + immutability triggers (`migrations/0001_init.sql`) |
| `app/audit/chain.py` | Canonical decision payload hashing, append-only event hash chain, chain verification |
| `app/api/` | JSON routes (`v1.py`), HTML routes/forms (`web.py`), RFC 9457 errors (`errors.py`), middleware (`security.py`) |
| `web/` | Autoescaped Jinja2 templates and CSP-compatible static JS/CSS (no CDN, no inline scripts) |
| `rules/`, `schemes/` | Authored versioned rule envelopes and scheme status metadata (`sisfs.json` is `closed` with no rules) |
| `sources/` | `manifest.json` (official URL/license metadata + demo excerpt SHA-256) and `demo/*.txt` curated synthetic excerpts |
| `scripts/` | `seed.py`, optional curator `fetch_sources.py`, offline `check_sources.py`, `check_report.py`, `check_secrets.py`, `verify_audit.py` |
| `eval/` | Gold locators/labels, offline harness (`run_eval.py`), schema-checked `report.json` and `report.md` |

## Data model

SQLite stores canonical JSON columns as TEXT with strict Pydantic validation in the service layer. Key records:

- **Documents/versions/pages/chunks/FTS**: `documents` (title, source URL, license, as-of, manifest id), `document_versions` (content SHA-256, MIME, stored path, page/char counts, `verified_at`), `doc_pages` (page text + hash), `chunks` (page, offsets, token count 300–700 target, text hash), and `chunks_fts` (FTS5 `unicode61`). Originals are stored by ID under `data/documents/` with `0600` and are never served inline; the internal `stored_path` is omitted from public document JSON (list/get API responses).
- **Schemes**: read from `schemes/*.json` (`PMEGP` active, `SUI` active, `SISFS` closed with `valid_to: 2026-05-31` and zero rules).
- **Profiles/notes**: `profiles` holds only metadata (`synthetic_label` matching `SYN-...`, scheme, two-letter state, as-of, version, soft-delete tombstone). On profile deletion the label is set to `[deleted]`, `deleted_at` is set, and the row remains (GET returns 404); notes, facts, jobs, and the queue item are deleted. `notes` holds note text, hash, and `retention_expires_at` (default 30 days); notes are never logged or audited.
- **Facts**: `facts` has `field_path`, typed `value_json`, `provenance` (`llm|manual|oracle`), optional method/model version, `status` (`proposed|accepted|rejected|superseded`), `version`, `supersedes_id`, and reject reason (stored only on the fact row). There is no citation or verified-badge field on a fact.
- **Decisions**: immutable `decisions` row stores scheme, as-of, engine/rule versions, outcome, per-rule results, input facts (field path, fact ID, version, `value_hash` = `sha256:` of canonical JSON of the raw fact value), input facts hash, missing paths, verified policy-citation snapshot, disclaimer/version, optional parent decision/origin (`evaluation|override`), canonical payload JSON and payload hash, and idempotency key. `value_hash` is not the raw value, but low-entropy values (booleans, enums, small integers) are guessable from the hash; decisions are retained after profile deletion.
- **Overrides**: append-only `overrides` row (`confirm`, `request_review`, `set_outcome`) retaining the free-text `reason` (up to 280 chars); `set_outcome` must link a new decision via `linked_decision_id`. Overrides are retained after profile deletion.
- **Review queue**: one `review_queue_items` row per profile with `status` `open|in_review|resolved`, optional linked decision, timestamps.
- **Jobs**: `jobs` records `extract_note`/`ingest_document` status, sanitized `error_code`, result reference, and expiry; never note text or raw values.
- **Audit**: `audit_events` with contiguous `seq`, UTC `ts`, type, actor, ID-only `entity_refs`, ID/status/path-only payload, `prev_hash`, `event_hash`, and optional `decision_payload_hash`.
- **Idempotency**: `idempotency_keys` keyed by `(scope, key)` with request hash, stored response, resource ID, 24-hour expiry.

SQLite pragmas: `busy_timeout=5000`, `journal_mode=WAL`, `foreign_keys=ON`, `secure_delete=ON`. `init_db` creates `data/` as `0700` and the DB as `0600`, applies migrations transactionally, runs WAL checkpoint, and quarantines corrupt DB/`-wal`/`-shm` files under `data/quarantine/` before recreating a fresh schema.

## Data flows

### 1. Policy ingestion and citation binding

```mermaid
sequenceDiagram
  participant Cur as Curator/seed/eval
  participant Ing as Ingestion pipeline
  participant DB as SQLite + FTS5
  participant Rule as Rule JSON + verifier
  participant Dec as Decision service
  Cur->>Ing: curated demo excerpt or policy PDF/text
  Ing->>Ing: MIME/magic, size/page/text/time limits,<br/>reject encrypted/JS/launch/embedded
  Ing->>Ing: normalize pages, chunk (target 300-700 tokens)<br/>never cross page boundaries
  Ing->>DB: document, version, pages, chunks, FTS (one transaction)
  Rule->>Rule: authored policy_refs: doc_id, doc_version,<br/>page, start/end, paragraph, quote_hash
  Dec->>DB: load stored pages + verified_at
  Dec->>Rule: verify_policy_ref (exact text, offsets, hash, TTL)
  Rule-->>Dec: verified PolicyCitation snapshot
```

- Rules are **authored manually** in `rules/<scheme>/<id>.json`; ingestion and uploads can never generate or modify rules.
- The default seed/evaluation ingests the committed curated synthetic excerpts in `sources/demo/*.txt` (UTF-8 text) with `verified_at = 2026-12-23`. The same ingestion path accepts curator PDFs/text via `POST /api/v1/documents` with magic-byte checks, a configurable upload cap (default 20 MiB; middleware rejects declared `Content-Length` over `max_upload_bytes + 1 MiB` with `413 upload_too_large`; API upload reads are bounded to `max_upload_bytes + 1`), 200-page cap, 1,000,000-character text cap, 30 s parse timeout, and **fail-closed** rejection of encrypted PDFs and active/embedded structures. PDF scanning rejects traversal/scan exceptions as `422 invalid_pdf` (`malformed`) and checks both reachable objects and raw bytes for `/JavaScript`, `/JS`, `/Launch`, `/OpenAction`, `/AA`, `/SubmitForm`, `/ImportData`, `/GoToE`, `/URI`, `/EmbeddedFile`/`/FileSpec` markers (`active_content` / `embedded_files`). Public document JSON omits internal `stored_path`.
- `verify_policy_ref` requires `doc_id`/`doc_version` match, page in range, `page_text[start:end] == paragraph`, `quote_hash == "sha256:" + sha256(paragraph)`, a `verified_at` not in the future, and `(as_of - verified_at).days <= 90`. Failure makes a preview stale and a decision/extraction `422 stale_source`. `assert_not_stale` also enforces the rule's `[effective_from, valid_to]` window and document freshness.
- `scripts/fetch_sources.py` is an optional curator-only network tool: it reads manifest URLs, enforces a 20 MiB/30 s cap, writes files and `FETCH_LOCK.json` under `sources/official/`, and never modifies rules/demo excerpts/`data/`. The app never calls it.

### 2. Applicant facts and local note normalization

1. A profile is metadata only: synthetic label, scheme, state, as-of.
2. Manual facts are added one field at a time and validated against `FACT_FIELDS` (16 fields; enum/integer/decimal/boolean types, ranges, ≤2 decimal places). An active fact for the field blocks another manual insert (`409 stale_collection`).
3. `POST /api/v1/profiles/{id}/extract` (or the case form):
   - rejects closed/archived schemes (`409 scheme_closed`), requires a note (or unexpired stored note), enforces `max_note_chars=4000`, and checks scheme/rule/document staleness and citation integrity;
   - runs `OllamaClient.preflight()` (GET `/api/tags` and `/api/ps` with a 1 s health timeout, no retries) and returns `503 llm_unavailable` on failure;
   - rejects with `409 conflict` (detail `extraction_in_progress`) when an `extract_note` job for the profile is already `queued` or `running`, checked before and again inside the transaction (so a later replacement note cannot race an active job);
   - stores the note with `note_hash` and 30-day retention, inserts a queued `extract_note` job, and returns `202 {job_id}`. No note text appears in job/audit/log records.
4. The worker entry point is **`app.services.jobs.run_job(job_id)`**. It requires the profile to exist with `deleted_at IS NULL`, loads the stored unexpired note, and fails the job (`llm_invalid_output`) before calling Ollama if estimated prompt tokens exceed configured `POLYDAE_PROMPT_TOKEN_BUDGET` (default 2,500; `app/extraction/prompt.py` also retains its 2,500-token builder cap). It marks the job running/failed/succeeded with sanitized `error_code` (`llm_unavailable`, `llm_invalid_output`, `internal_error`), builds the strict schema prompt (note delimited in `<applicant_note>`, with `</applicant_note>` neutralized), calls Ollama `POST /api/chat` with `format=<json schema>`, `temperature=0`, `seed=0`, `num_ctx=4096`, `keep_alive="10m"`, and a 120 s extract timeout, parses JSON strictly, validates every field, allows at most one repair retry with a sanitized error summary, and inserts `proposed` facts with `llm` provenance only for fields that have no active fact. Before inserting facts, its final transaction re-checks that the profile still exists and is not deleted and that the `extract_note` job still exists in `running` state for that profile; otherwise it fails cleanly with sanitized `internal_error` and inserts nothing. It never auto-accepts and never creates citations.
5. A human accepts, edits, or rejects each fact individually using ETags (`If-Match`). Accepting unchanged keeps the fact ID and provenance and increments version; accepting with a value creates a new `manual` fact that supersedes the old one (no prior LLM provenance/span and no verified badge). Reject records a reason on the fact only. There is no bulk accept action.

> **v0.1 job lifecycle note:** the web process **does not** automatically dispatch queued jobs. `run_job` is a separate callable (covered by tests) and must be invoked by a worker/operator; the UI polls `/api/v1/jobs/{job_id}` for a job whose state can remain `queued` without that invocation.

### 3. Decision, override, and audit flow

```mermaid
sequenceDiagram
  participant U as UI/API client
  participant S as PolicyService
  participant R as Rule engine
  participant D as SQLite + audit
  U->>S: POST /profiles/{id}/decisions (Idempotency-Key, as_of?)
  S->>S: load active profile; reject closed scheme (409)
  S->>S: check rule validity + 90-day TTL + verify policy refs (422 stale_source)
  S->>D: load accepted facts + rule envelopes
  S->>R: decide(rules, accepted_facts)
  R-->>S: rule_results, outcome, missing_paths
  S->>D: insert immutable decision + citations snapshot<br/>+ decision.created audit (bound payload hash) + queue + idempotency
  S-->>U: 201 DecisionPayload
  U->>S: POST /decisions/{id}/overrides (Idempotency-Key, action, reason)
  S->>D: insert append-only override; confirm/request_review or<br/>new linked decision for set_outcome + audit events
```

- Effective `as_of` is the request `as_of` if supplied, otherwise the profile's `as_of`; it is recorded in the decision and used for staleness checks.
- Accepted facts are referenced in the decision by `{field_path, fact_id, version, value_hash}` (never raw values); the input facts hash is SHA-256 of canonical JSON of those references.
- Outcomes: any eligibility rule `FAIL` → `ineligible`; else any eligibility `UNKNOWN` → `needs_review`; else `eligible`. Zero accepted facts yields `needs_review`.
- `confirm` and `request_review` append a disposition (queue becomes `resolved` or `in_review`) and never edit the decision. `set_outcome` is allowed once per decision, creates a **new** linked decision (`origin: "override"`, `parent_decision_id` set), and leaves the original immutable.
- Idempotency applies to `POST .../decisions` and `POST .../overrides`: scope is method+path, TTL is 24 h, same key+request hash replays the stored response, different hash returns `409 idempotency_mismatch`.
- Policy citations in a decision are the verified refs for every rule of the scheme, in rule then ref order, with `rule_id`, `rule_version`, and `verified_at`.

### 4. Web routes and UI behavior

- `GET /` → `303 /review-queue`.
- `GET /review-queue`: status filter (`all|open|in_review|resolved`), cursor pagination (`limit` 1–100, default 20), new synthetic case form.
- `GET /cases/{profile_id}`: profile/scheme context, note + normalization form, per-fact accept/edit/reject forms, add-manual-fact form, decision preview/rule trace with citations on rules only, archived read-only notice for closed schemes (mutating forms hidden/disabled), latest decision link. Closed/archived schemes (including SISFS) are read-only at the JSON API too: fact reads and profile metadata remain readable, while extraction, decision creation, and manual/accept/reject fact writes return `409 scheme_closed`.
- `GET /decisions/{decision_id}`: immutable decision record, rule trace, policy-citation snapshot, input-fact refs, override forms/history, audit events and chain status, audit limitation wording.
- Form POSTs are CSRF-protected, validate Host/Origin, and use 303 PRG redirects: `/cases`, `/cases/{id}/extract`, `/cases/{id}/facts/manual`, `/cases/{id}/facts/{fid}/accept`, `/cases/{id}/facts/{fid}/reject`, `/cases/{id}/decisions`, `/decisions/{id}/overrides`.
- Templates use autoescaping; untrusted values are never passed through a safe filter, `source_url` is rendered as a link only for `http(s)` with `rel="noopener noreferrer"`, and highlighting (if used) wraps already-escaped text. Static JS reads a CSRF meta tag, polls jobs via same-origin fetch, and uses `textContent`. The exact disclaimer is persistently rendered in the layout.

## Security, privacy, and prompt-injection posture

| Control area | Implementation |
| --- | --- |
| Trust boundary | **Single trusted local user; no accounts/authentication/RBAC**; host OS account/filesystem/`.env`/SQLite DB/Docker daemon/host Ollama are trusted. Loopback binding, Host/Origin/CSRF, and CSP are defense-in-depth, not multi-user isolation; data is unencrypted at rest under `./data` |
| Network boundary | Uvicorn binds `127.0.0.1:8000`; Compose uses `network_mode: host` with no `ports:` mapping; Ollama URL validator rejects non-loopback hosts; no outbound HTTP in app runtime; no telemetry |
| Request integrity | Host allowlist default `127.0.0.1:8000,localhost:8000` (else `400 invalid_host`); declared `Content-Length > max_upload_bytes + 1 MiB` rejected early with `413 upload_too_large`; mutating methods require same-origin `Origin` and, if present, `Sec-Fetch-Site: same-origin`; `X-POLYDAE-CSRF` header (API/fetch) or hidden form `csrf_token` compared with constant-time UTF-8 byte equality (malformed/non-ASCII/wrong tokens → `403 csrf_failed`, never 500); form parsing only for URL-encoded/multipart bodies; no CORS headers ever |
| Browser hardening | CSP `default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`; `X-Content-Type-Options: nosniff`; `Referrer-Policy: no-referrer` on all responses including errors/static; `Cache-Control: no-store` on dynamic responses (not `/static/`); `/docs`, `/redoc`, `/openapi.json` disabled; Jinja autoescape; no inline scripts |
| XSS | Autoescaped templates, no unsafe filter on untrusted fields (titles, URLs, licenses, notes, rejection reasons, quotes), server-side escape-then-mark where highlighting applies, `http(s)`-only links with `noopener noreferrer`, JS `textContent` only |
| Document ingestion | Policy-only uploads; magic-byte/MIME checks; configurable upload cap (default 20 MiB; API upload read bounded to cap+1) / 200 pages / 1,000,000 chars / 30 s parse caps; fail-closed scanner (errors → `422 invalid_pdf`) rejects encrypted PDFs and `/JavaScript`, `/JS`, `/Launch`, `/OpenAction`, `/AA`, `/SubmitForm`, `/ImportData`, `/GoToE`, `/URI`, `/EmbeddedFile`/`/FileSpec` markers in reachable objects or raw bytes; stored by ID under `data/documents/` (`0600`); never served inline; internal `stored_path` omitted from public JSON; `source_url` never fetched (SSRF prevention) |
| Prompt injection | Applicant note is untrusted data in a delimited prompt (`</applicant_note>` neutralized); configured prompt-token budget checked in `run_job` before Ollama (default 2,500) and builder cap retained; the local model has no tools, shell, filesystem, network, or rule-write path; strict JSON schema + Pydantic validation + max 1 repair; proposals only (`llm`), no auto-accept; rule files/versions are never written by extraction; extraction rejects concurrent active jobs (`409 conflict`) and `run_job` re-checks profile/job liveness before inserting facts; adversarial coverage is a small smoke set (`tests/test_injection_fixtures.py`, 4 fixtures: prompt injection/no mutation, malicious PDF/text rejection, citation tampering rejection, no outbound network), not a guarantee |
| Error/log hygiene | RFC 9457 `application/problem+json` (`type`, `title`, `status`, `detail`, `instance`, `code`); 422/500 strip validation input/ctx/raw; logs contain only method/path/status/code; no note text, policy quotes, raw fact values, rejection reasons, override reasons, or deleted labels in errors/logs/audit/decisions (override reasons live on append-only `overrides` rows) |
| PII and retention | Synthetic labels only (`SYN-...`); notes/jobs expire after 30 days and are purged at startup/`purge_expired`; closed/archived schemes reject writes with `409 scheme_closed`. **Profile deletion is not full erasure:** it deletes notes, facts, jobs, and the queue item and sets the label to `[deleted]`, but immutable decisions remain with `profile_id` and input fact refs containing `value_hash` (low-entropy booleans/enums/small integers are guessable), rule results and citation snapshots; append-only overrides retain free-text `reason`; audit events and 24-hour idempotency records also remain. `data/` is `0700`, DB/files `0600`, `secure_delete=ON`; **prototype is not DPDP compliant** |
| Dependency/runtime | Loopback-only Ollama model `qwen2.5:1.5b`; Docker base image pinned by digest; container runs as host UID/GID; direct dependencies exact-pinned in `requirements.txt`/`pyproject.toml`; no hash-pinned `requirements.lock`, transitive dependency pins are not locked, and no dependency CVE scan has been run (accepted prototype limitation) |

## Audit integrity

### Recorded events

Audit event types are constrained by schema: `document.ingested`, `document.deleted`, `profile.created`, `profile.deleted`, `fact.created`, `fact.accepted`, `fact.edited`, `fact.rejected`, `decision.created`, `override.created`. Entity refs and payloads contain identifiers, field paths, statuses, actions, hashes, and codes only — never note text, quote text, raw values, or rejection/override reasons. (Override reasons are stored on the append-only `overrides` row, not in audit events or decision payloads.)

### Hash construction

- Canonical JSON: `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)` with decimals as canonical strings.
- `decision_payload_hash = SHA-256(canonical_json(DecisionPayload.model_dump(mode="json")))` — bare 64 lowercase hex, excluding audit-only fields.
- For each event:
  - `event_hash = SHA-256(prev_hash + canonical_json(body))`, where `body` contains `seq`, `ts`, `type`, `actor`, `entity_refs`, `payload`, `prev_hash`, `decision_payload_hash`.
  - `prev_hash` is 64 zeroes for sequence 1, otherwise the previous row's `event_hash`.
  - Sequence is `MAX(seq)+1` computed inside a `BEGIN IMMEDIATE` transaction.
- `decision.created` events bind the stored decision payload hash. `verify_chain` checks: contiguous sequence `1..N`, `prev_hash` linkage, recomputed `event_hash`, and for `decision.created` that the event's `decision_payload_hash` matches both the stored `decisions.decision_payload_hash` and `SHA-256(decisions.decision_payload_json)` (plus canonical JSON consistency).

### Immutability and limitation

SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers abort modifications to `decisions`, `audit_events`, and `overrides` (`immutable:<table>`). `scripts/verify_audit.py` exposes chain verification on the local DB.

**Audit limitation (exact wording used in UI/API and to be preserved in docs):** *“detects local row edits unless the chain is recomputed; no external anchor; not tamper-proof against local root”*. Timestamps are UTC formatted `YYYY-MM-DDTHH:MM:SSZ` from the local clock (truncated microseconds) and are not trusted time.

## Configuration and deployment

- **Settings (`app/config.py`):** loaded from environment variables or optional `.env` (`POLYDAE_DATA_DIR`, `POLYDAE_DB_PATH`, `POLYDAE_RULES_DIR`, `POLYDAE_SCHEMES_DIR`, `POLYDAE_TEMPLATES_DIR`, `POLYDAE_STATIC_DIR`, `POLYDAE_ALLOWED_HOSTS`, `POLYDAE_CSRF_TOKEN`, `OLLAMA_HOST`, `POLYDAE_OLLAMA_MODEL`, `POLYDAE_OLLAMA_VERSION_PIN`, `POLYDAE_MODEL_DIGEST_PIN`, timeouts, `POLYDAE_SOURCE_TTL_DAYS=90`, `POLYDAE_NOTE_RETENTION_DAYS=30`, `POLYDAE_MAX_UPLOAD_BYTES=20971520`, `POLYDAE_MAX_NOTE_CHARS=4000`, `POLYDAE_PROMPT_TOKEN_BUDGET=2500`). Ollama must resolve to loopback.
- **Local run:** `make run` falls back to `uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000` when Docker Compose is unavailable.
- **Compose run:** one `api` service built from `python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf`, running as `${UID:-1000}:${GID:-1000}`, mounting `./data:/app/data`, `network_mode: host`, build `network: host`, `env_file: .env` with container-absolute data/DB/rules/schemes/templates/static overrides, no `ports:`. The Dockerfile copies `app/`, `web/`, rules/schemes/scripts/eval/sources/tests, and root release/test assets (`LICENSE`, `THIRD_PARTY_NOTICES`, `.env.example`, `.gitignore`, `README.md`, `docs/`); `.dockerignore` excludes `.git`, `.venv`, `data`, `.env`, caches, `.agent-workspace`, `.worktrees`, `sources/official`, and local files. **Verified 2026-12-24:** Docker Engine 29.10.2 / Compose v5.8.1 built `polydae-api:local` (image ID `sha256:f41b32afd4ea3c3bd96ed3126089da774cf25e5f721982d6720d1f5fae6cd430`), `docker compose run --rm api pytest -q` passed 305 tests, seed succeeded, and `up` served `/review-queue` 200 with `/api/v1/health` `ok` (DB + GPU Ollama 0.40.25 + `qwen2.5:1.5b`). Observed versions and accepted prototype limitations are recorded in [`docs/BUILD_LOCK.md`](BUILD_LOCK.md).
- **Health:** `GET /api/v1/health` probes DB (`SELECT 1`, 0.5 s timeout) and Ollama preflight (1 s timeout) without raising; reports `ok`/`degraded` inside a 200 response plus app/engine/rule-set/disclaimer/optional Ollama pins.

See [`README.md`](../README.md) for Quickstart and API summary, [`docs/RULES.md`](RULES.md) for rule semantics, [`docs/EVAL.md`](EVAL.md) for evaluation, and [`docs/SOURCES.md`](SOURCES.md) for source provenance and hashes.
