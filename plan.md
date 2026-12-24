# Plan: Policy-to-Decision — Local-First MSME/Startup Eligibility Copilot

> **Implementation status note (current): v0.1 is implemented.** This file is the **original design/plan document**, preserved for design history and not as a statement that the repository is planning-only. For current behavior, setup, verification, and honest limitations, see [`README.md`](README.md) and [`docs/`](docs/) (especially [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/EVAL.md`](docs/EVAL.md), [`docs/RULES.md`](docs/RULES.md), [`docs/SOURCES.md`](docs/SOURCES.md), and [`docs/BUILD_LOCK.md`](docs/BUILD_LOCK.md)).
>
> **Deviations in the implemented v0.1 snapshot:** DPIIT Recognition is deferred/not implemented (v0.2 plan); screenshots, a 12s GIF, and a 2:18.9 narrated video are **now produced** under [`docs/DEMO.md`](docs/DEMO.md) (2026-12-24, synthetic demo data only; exact disclaimer in captions/end card); the SUI separate “margin 15%” condition is **not encoded** as a canonical fact or rule in v0.1 (tracked as an open verification item in [`docs/RULES.md`](docs/RULES.md)); the committed policy text is **curated synthetic demo excerpts**, not the official documents; and no hash-pinned `requirements.lock` exists (accepted prototype limitation in [`docs/BUILD_LOCK.md`](docs/BUILD_LOCK.md)). Later verification (2026-12-24) built and tested the Docker Compose image (305 tests passed in-container) and ran the committed evaluation with live Ollama 0.40.25 + `qwen2.5:1.5b` (GPU mode; LLM rows now populated, honestly showing a weak 1.5B baseline). Media assets were captured from the committed UI and seeded synthetic data (normalization clip uses live local Ollama); see [`docs/DEMO.md`](docs/DEMO.md). A 25-second launch film was also generated with the downloaded `/brag` skill + HyperFrames (`brag-output/brag.mp4`), and the project license was updated to GPL-2.0-or-later (see README/THIRD_PARTY_NOTICES for the Apache-2.0 dependency compatibility note). The implemented prototype assumes a single trusted local user with no auth/RBAC, is not DPDP compliant, and profile deletion is not full erasure (decisions/overrides retain value hashes, including guessable low-entropy hashes, and override reasons). The original plan text below is retained as written (including its planned artifacts such as `requirements.lock`, screenshots, GIF, video, and DPIIT/SUI-margin scope), except for this status note and the clarified historical status line immediately below.

**Original plan status (historical, superseded by the status note above):** planning only at authoring time (no code, data, or benchmarks existed yet). **Audit-revised 2026-12-23** after independent reviewer and security audits (both CHANGES_REQUIRED). Target: one week, 28–42 focused hours (4–6 h/day), including setup and a half-day buffer. Policy/rule details are as of 2026-12-23 and require D2/D3 source re-verification before publishing.

## 1. Executive summary & LinkedIn/recruiter positioning

**One-liner:** A local-first eligibility copilot for two live schemes: a curated, versioned policy corpus plus authored JSON rules decide **eligible / ineligible / needs review**, while a small local LLM only normalizes an applicant note into proposed facts for per-fact human review. Policy citations explain rule thresholds; they are never fabricated as applicant-fact evidence.

| Role | What the repo demonstrates |
|---|---|
| ML/AI engineer | Schema-constrained applicant-note normalization with a small local model, strict validation, plain regex baseline, layered evaluation (rule consistency vs normalization vs end-to-end), adversarial/injection fixtures, and honest limitations |
| Forward Deployed Engineer | Ambiguous public-sector policy encoded in a versioned boolean DSL, strong-Kleene three-valued evaluation, per-fact review, review queue, immutable audited decisions, loopback-only Compose deployment, explicit cut lines |
| Recruiter / LinkedIn reader | Three-route demo, 12s GIF, 2-min video, reproducible after-prerequisites setup, report-only metrics with confidence intervals, and an explicit responsible-AI stance |

**Design themes:** structured extraction, explainable/responsible AI, and neurosymbolic propose-then-decide applied to a real policy workflow — not an official determination tool.

## 2. Goals, non-goals, success criteria

**Goals (v0.1)**
- Cover **2 live schemes: PMEGP and Stand-Up India (SUI)**: 8 core rule groups, 1 informational subsidy rule, and a separate scheme-status gate. Keep an **archived, read-only SISFS tab** (closed; no decisions).
- Treat curated policy documents as the only policy source. Rules are authored/versioned JSON referencing approved policy-document versions; rules are never generated or mutated from uploaded or untrusted text.
- Applicant facts come from a structured form or a free-text applicant note. The LLM only normalizes that note into proposed field values (`llm` provenance, no citation claim); a human accepts, edits, or rejects each fact. Edited facts become new `manual` versions with no verified badge.
- Policy citations exist in rule definitions/decisions to show why a threshold exists. Decisions carry rule/source versions and a policy-citation snapshot; decisions are immutable and audit-visible.
- Deliver a reproducible offline runtime and demo after prerequisites: Docker Engine + Compose v2, host Ollama running with the pinned model pulled, and policy sources fetched.

**Non-goals**
- No DPIIT Recognition in v0.1 (v0.2/stretch; source remains in the source manifest for later). No CGTMSE, MUDRA, or SISFS decisions.
- No OCR, multi-user auth/RBAC, public hosting, hosted LLM API at runtime, telemetry, fine-tuning, vector DB, FastEmbed, or cold second annotation in v0.1 (explicit cuts/future work).
- No PDF JavaScript/actions/embedded files, no government submission, no redistribution of the policy corpus.

**Success criteria (measured at D6/D7; empirical thresholds are report-only)**
- Truth-table and rule-engine invariant tests pass; E1 rule/gold consistency has 0 fixture mismatches (a sanity check, not accuracy).
- E2/E3 run on 30 inputs with honest denominators and acceptance policies. Auto-accept terminal errors are reported with Wilson 95% CIs; 0/30 observed has an upper bound of about 11% (do not claim a zero-error guarantee).
- All 9 rules (8 core + R05 informational) have verified policy citations; policy-citation coverage is 100% deterministic; 4 injection fixtures pass their explicit assertions.
- API tests pass for status/staleness/ETag/idempotency/override/audit triggers; CSP/XSS, malicious-PDF, CSRF/Host/Origin, and PII-canary tests pass.
- After prerequisites, `docker compose up --no-build` works with external network disabled; `ss -ltn` shows only loopback; 3 UI routes work.
- README, generated eval table, 3 screenshots, 12s GIF, 2-min video, `docs/LINKEDIN.md`, and disclaimer are present and reconciled.

## 3. Constraints & hardware reality

- Machine: Arch Linux, Ryzen 5 6600H, 14 GB RAM (~3 GB free now), RTX 4050 Laptop 6 GB VRAM, ~39 GB free disk.
- Docker Engine/Compose are **not installed yet**; D1 includes setup time and preflight. The `docker` group is root-equivalent; document this warning.
- No hosted LLM API at runtime; runtime offline after one-time downloads. Single trusted local user on loopback; text-native PDFs only (OCR excluded).
- Default model is **qwen2.5:1.5b (Apache-2.0)**, also used for CPU fallback. `qwen2.5:3b` is optional/non-default only after license review and is not part of v0.1 evaluation.
- One week at 28–42 focused hours, including setup and a half-day buffer; scope cuts are explicit in §13.

## 4. Domain scope, rules, sources (as of 2026-12-23)

**Build:** PMEGP and Stand-Up India. **Archived read-only tab:** SISFS (closed; last date 31 May 2026; no decisions). **Excluded:** CGTMSE, MUDRA, DPIIT Recognition (v0.2). Curated policy text is stored locally with source URL/license/version metadata; the corpus is not redistributed in the repo.

Rules live in `rules/<scheme>/<version>.json`; status, effective/valid dates, source references, and `judgement_heavy` are data, not code. Rule IDs are fixed across code, eval, and UI.

| Rule | Scheme | Effect | Encoded criterion (from cited source) | Missing/judgement handling |
|---|---|---|---|---|
| R01 | PMEGP | eligibility | Applicant age > 18 | UNKNOWN if missing/conflicting |
| R02 | PMEGP | eligibility | New project only (`not` expansion/upgrade of existing unit) | UNKNOWN if unclear |
| R03 | PMEGP | eligibility | Education ≥ Class 8 **conditional** on manufacturing > ₹10L or service > ₹5L | UNKNOWN if sector/cost/education missing |
| R04 | PMEGP | eligibility | Project cost cap: manufacturing ≤ ₹50L; service/trading ≤ ₹20L | FAIL only on verified value |
| R05 | PMEGP | informational | Subsidy rate: 15% urban / 25% rural (general); 25% urban / 35% rural (special categories) | Display only; excluded from eligibility aggregation |
| R06 | PMEGP | eligibility | One per family; Udyam registration; negative-list activity; default/judgement flags | Mixed; judgement-heavy/ambiguous → UNKNOWN, never auto-FAIL |
| R07 | SUI | eligibility | Age > 18; greenfield/first-time venture | UNKNOWN if missing/unclear |
| R08 | SUI | eligibility | Woman or SC/ST individual, **or** non-individual entity with ≥51% qualifying promoter shareholding/control | UNKNOWN on ownership/control ambiguity |
| R09 | SUI | eligibility | No default; loan ₹10L–₹1Cr; own contribution ≥10%; margin 15% | UNKNOWN if financial inputs unclear |

**Status gate (separate from rule aggregation):** scheme metadata carries `status: active|closed`, `effective_from`, `valid_to`. SISFS is `closed`; its tab is read-only and decision POST returns `409 scheme_closed`. No SISFS rules are evaluated.

**Official sources** (record URL, retrieval date, sha256, license in `docs/SOURCES.md`; no corpus in git):
- PMEGP Revised Guidelines, 07 Dec 2023: https://pmegp.msme.gov.in/Documents/UserManual/Revisedguidelines07.12.2023.pdf
- Stand-Up India features: https://standupmitra.in/Home/SUISchemes ; guidelines: https://standupmitra.in/Home/SchemeGuidelines
- PIB continuation release, 11 Nov 2026: https://pib.gov.in/PressReleasePage.aspx?PRID=2334979
- SISFS guidelines (archived tab only): https://startupindia.gov.in/content/dam/invest-india/Templates/public/Guidelines%20for%20Startup%20India%20Seed%20Fund%20Scheme.pdf
- Startup Schemes Playbook, June 2026: https://www.startupindia.gov.in/content/dam/startupindia/homebanners/Startup-Schemes-Playbook-June-2026.pdf
- DPIIT recognition source (v0.2 only, retained in manifest): https://www.startupindia.gov.in/content/sih/en/startupgov/startup_recognition_page.html
- Startup India Gazette, 06 Feb 2026 (reference only): https://www.startupindia.gov.in/content/dam/invest-india/Templates/public/Gazette_060226.pdf

**Volatility:** status, amounts, special-category/negative-list wording, and state variations can change. Source re-verification is per-rule at D2 and D3; every result shows the as-of date and "verify with the authority".

## 5. User workflow & UX (3 routes; server-rendered Jinja2 + vanilla JS/CSS, no CDN)

Routes: **Case workspace** `/cases/{id}` (profile + note normalization + fact review + decision), **Decision/audit view** `/decisions/{id}`, and **Review queue** `/review-queue`. Flow: open case → normalize note and/or add manual facts → review each fact → decide → view decision/audit; queue links back to cases.

```
[1 Case workspace /cases/{id}]
Case SYN-CASE-01   Scheme PMEGP   State UP   As-of 2026-12-23
Profile metadata here only; no eligibility fields on the profile.
Applicant note: [ free text; synthetic only ]  [Normalize note] -> 202 job
Proposed facts (no policy quote, no verified badge):
  age = 34          provenance: llm     [accept][edit][reject]
  sector = mfg      provenance: manual  accepted
  [add manual fact]
Decision panel: PMEGP — NEEDS REVIEW
Policy citations (from rule JSON policy_refs; shown on the RULE, not the fact):
  R01 age > 18    "policy quote matched verbatim; threshold manually reviewed" [p.4]
  R06 default/judgement UNKNOWN — missing: family_availed, judgement
[Make decision]  Disclaimer: Decision support only — not legal, financial, or official eligibility advice…
```

```
[2 Decision/audit /decisions/{id}]                 [3 Review queue /review-queue]
Decision d_7f3a  PMEGP  needs_review               Status: [open][in_review][resolved]
Rule trace: R01 PASS, R02 PASS, R03 PASS,          #42 SYN-CASE-01  PMEGP  open
R06 UNKNOWN; policy refs + verified hashes         #41 SYN-CASE-02  SUI    open
Audit: seq/type/time/hash; chain check +          next cursor / limit 20
limitation statement; override history             [Open case]
```

- Profile creation captures synthetic label, scheme, state, and as-of; eligibility inputs are versioned facts only. The note is an untrusted PII-bearing input, never logged/audited; normalization only proposes field values.
- Each fact shows provenance (`llm|manual`), status, and accept/edit/reject controls. **No bulk acceptance action; per-fact acceptance only.** Editing an accepted LLM fact creates a new manual version, supersedes the old version, and shows no verified badge. Invalid proposals are rejected with a reason.
- Policy citations show source title/URL, page/paragraph, and the badge text **"policy quote matched verbatim; threshold manually reviewed"**; the badge means citation integrity plus human threshold review, not that the applicant fact is verified.
- Decision view lists per-rule status, inputs, missing paths, policy-citation snapshot, and override history. Overrides never edit a decision: `confirm` and `request_review` append a disposition; `set_outcome` creates a new linked decision. Review queue lists `open`, `in_review`, and `resolved` cases; audit shows hash chain plus the anchor limitation.
- Accessibility: semantic labels, keyboard focus states, high-contrast text, no color-only status (text + icon), persistent exact disclaimer.

## 6. Architecture

```mermaid
flowchart LR
  B[Browser 127.0.0.1:8000] --> W[FastAPI: UI + /api/v1]
  W --> S[Services: profiles, facts, decisions, jobs, audit]
  S --> R[Rule engine: pure Python AST, 3-valued]
  R --> RJ[rules JSON + policy_refs]
  S --> DB[(SQLite + FTS5 + WAL; ./data)]
  S --> A[Audit hash chain; triggers]
  S --> X[Note normalization: schema prompt -> Pydantic -> proposals]
  X --> O[Host Ollama 127.0.0.1:11434 qwen2.5:1.5b pinned]
  I[Curated policy ingestion + FTS5] --> DB
  I --> V[Policy citation validator]
  W -. loopback only; no outbound network .-> N[(Internet)]
```

**Modules (modular monolith):** `app/api` (routers, RFC 9457, ETags, Host/Origin/CSRF checks), `app/domain` (models, fact mutations, retention), `app/rules` (loader + engine; **no FastAPI/SQLite/network imports**), `app/ingestion` (pypdf controls, policy chunking, FTS5), `app/extraction` (note normalization prompt, strict validation, proposed facts), `app/services` (transactions, idempotency), `app/db` (SQL/migrations), `app/audit` (hash chain, verification), `web/` (Jinja2, static JS/CSS), `rules/` (versioned JSON), `schemes/` (status metadata), `scripts/`, `eval/`, `tests/`, `docs/`. `data/` is gitignored.

**Policy pipeline:** `scripts/fetch_sources.py` fetches only manifest URLs during setup (never app runtime), records URL/sha256/retrieved_at/license, and does not commit the corpus. Policy ingestion validates magic bytes/PDF controls, stores files by ID, extracts section/page-aware text, chunks 300–700 tokens, and indexes FTS5. Policy retrieval is curator/audit-side (top-k 3–5 chunks; any optional policy-context prompt ≤2500 tokens) and cannot write rules. Rules are manually authored/versioned JSON with page/paragraph/offset/hash policy refs.

**Normalization flow:** structured form facts are manual; free-text note → capped prompt ≤2500 tokens containing schema + delimited note → local Qwen temp 0, JSON-schema constrained → Pydantic strict validation, max 1 repair retry → proposed facts with `llm` provenance and **no policy citation**. Failures are stored with a sanitized reason and never auto-accepted. Human accepts/edits/rejects per fact.

**Decision flow:** check scheme status (`409 scheme_closed`) and source staleness/rule validity (`422 stale_source`) → load accepted facts + rule version → evaluate AST → verify rule policy refs against stored approved document versions/hashes → snapshot policy citations, versions, and as-of → insert immutable decision + audit event, return 201 (idempotent).

```mermaid
sequenceDiagram
  participant U as UI
  participant A as FastAPI
  participant E as Normalization
  participant O as Ollama
  participant D as SQLite/Audit
  U->>A: POST /profiles/{id}/extract {note}
  A->>O: preflight reachability
  A-->>U: 202 job (job may later fail llm_unavailable)
  A->>E: run bounded normalization
  E->>O: chat JSON-schema, temp 0, no policy context
  O-->>E: proposed field values
  E->>E: Pydantic strict; no citation claim
  E->>D: proposed facts (llm provenance) + job
  U->>A: accept/edit/reject facts (If-Match, per fact)
  U->>A: POST /profiles/{id}/decisions (Idempotency-Key, as_of)
  A->>A: status gate, staleness, pure engine, verify policy refs
  A->>D: immutable decision + policy snapshot + audit
  A-->>U: 201 decision
```

## 7. Data model, schemas & rule-engine semantics

Core SQLite records (JSON columns validated by Pydantic v2 strict models):
- **Document** (`type=policy` only; no applicant uploads): id, title, source_url, license, sha256, mime, stored_id/path, source_manifest_id, version, as_of, retrieved_at, verified_at, sanitized_at. **DocumentVersion** + **Chunk** (doc_version_id, page, section, start/end char, token_count 300–700, text_hash) indexed by FTS5. Originals are never served inline.
- **Scheme** metadata: id, name, status `active|closed`, effective_from, valid_to, source refs. **Profile** metadata only: id, synthetic_label, scheme_id, state, as_of, created/updated, version/ETag. **ApplicantNote**: profile_id, text (PII class high, capped for prompt budget), note_hash, retention_expires_at; never logged/audited.
- **Fact** (canonical schema with value_type: enum|integer|decimal|boolean|date|string, unit, enum_ref, pii_class: none|low|sensitive|high): profile_id, field_path, value, provenance `llm|manual|oracle`, method/model version, status `proposed|accepted|rejected|superseded`, version, supersedes_id, ETag. No policy citation or verified badge on facts; accepted/edit/reject mutations create versions.
- **PolicyCitation** (snapshot): rule_id/version, doc_id/doc_version, page, paragraph, start_char, end_char, quote_hash, verified_at. **Decision**: id, profile_id, scheme/rule versions, engine version, as_of, outcome `eligible|ineligible|needs_review`, per-rule results, missing fact paths, policy-citation snapshot, input_facts_hash, disclaimer_version, created_at, idempotency_key; immutable.
- **Override**: id, decision_id, actor, reason (required), action `confirm|request_review|set_outcome`, linked new decision id (only for `set_outcome`), created_at; append-only. **ReviewQueueItem**: case/decision ref, status `open|in_review|resolved`, timestamps; pagination by cursor.
- **AuditEvent**: seq, ts (UTC, local-clock caveat), type, actor, entity refs, payload, prev_hash, event_hash, `decision_payload_hash` for decision events. **Job**: id, type, status, sanitized error_code (`llm_unavailable` etc.), result ref. **IdempotencyKey**: endpoint+profile+key scope, payload_hash, response ref, expires_at (24h).

**Rule DSL.** Rule envelope: `{id, version, scheme, effect:"eligibility"|"informational", status, effective_from, valid_to, policy_refs:[{doc_id, doc_version, page, paragraph, start_char, end_char, quote_hash}], root}`. Node types are exactly `all`, `any`, `not`, `when`, `criterion`; criterion metadata is `{field, op, value, value_type, unit?, enum?, required, judgement_heavy, effect:"eligibility"|"informational"}`. Unknown versions/ops fail load/tests. Top-level aggregation is the conjunction of eligibility rules only; informational rules are excluded. Closed status is a gate, not a rule.

**Strong-Kleene semantics at every node** (PASS=true, FAIL=false, UNKNOWN=unknown; NOT swaps PASS/FAIL and preserves UNKNOWN; AND: any FAIL→FAIL, else any UNKNOWN→UNKNOWN, else PASS; OR: any PASS→PASS, else any UNKNOWN→UNKNOWN, else FAIL; `when`: condition FAIL→PASS (not applicable), condition PASS→evaluate `then`, condition UNKNOWN→UNKNOWN). A `judgement_heavy` criterion that would FAIL is coerced to UNKNOWN before propagation, so judgement can never be the sole automatic FAIL. Missing required facts → UNKNOWN. Informational rules select/display output (rate or "not computable") but never affect outcome. Truth tables for all connectives (all 3×3 pairs) and R03/R06/R08 branches are written and reviewed **before** engine code.

```text
Rule schema: {id, version, scheme, effect, status, effective_from, valid_to, policy_refs:[...], root}
Node = Criterion | {type:"all"|"any", children:[Node]} | {type:"not", child:Node} | {type:"when", "if":Node, then:Node}
Criterion = {field, op, value, value_type, unit?, enum?, required, judgement_heavy, effect}
```
```json
{"id":"R03","version":"2026.12.1","scheme":"PMEGP","effect":"eligibility","status":"active","effective_from":"2026-12-23","valid_to":null,
 "policy_refs":[{"doc_id":"pmegp-guidelines-2023-12-07","doc_version":"sha256:...","page":4,"paragraph":"...","start_char":0,"end_char":0,"quote_hash":"sha256:..."}],
 "root":{"type":"when",
  "if":{"type":"any","children":[
   {"type":"all","children":[
    {"type":"criterion","field":"sector","op":"eq","value":"manufacturing","value_type":"enum","required":true,"judgement_heavy":false,"effect":"eligibility"},
    {"type":"criterion","field":"project_cost_inr","op":"gt","value":1000000,"value_type":"integer","unit":"INR","required":true,"judgement_heavy":false,"effect":"eligibility"}]},
   {"type":"all","children":[
    {"type":"criterion","field":"sector","op":"eq","value":"service","value_type":"enum","required":true,"judgement_heavy":false,"effect":"eligibility"},
    {"type":"criterion","field":"project_cost_inr","op":"gt","value":500000,"value_type":"integer","unit":"INR","required":true,"judgement_heavy":false,"effect":"eligibility"}]}]},
  "then":{"type":"criterion","field":"education_level","op":"gte_rank","value":"class_8","value_type":"enum","required":true,"judgement_heavy":false,"effect":"eligibility"}}}
```
```json
{"id":"R08","root":{"type":"any","children":[
 {"type":"all","children":[
  {"type":"criterion","field":"entity_type","op":"eq","value":"individual","value_type":"enum","required":true,"judgement_heavy":false,"effect":"eligibility"},
  {"type":"any","children":[
   {"type":"criterion","field":"applicant_category","op":"eq","value":"woman","value_type":"enum","required":true,"judgement_heavy":false,"effect":"eligibility"},
   {"type":"criterion","field":"applicant_category","op":"eq","value":"sc_st","value_type":"enum","required":true,"judgement_heavy":false,"effect":"eligibility"}]}]},
 {"type":"all","children":[
  {"type":"criterion","field":"entity_type","op":"eq","value":"non_individual","value_type":"enum","required":true,"judgement_heavy":false,"effect":"eligibility"},
  {"type":"criterion","field":"qualifying_promoter_control_pct","op":"gte","value":51,"value_type":"number","unit":"percent","required":true,"judgement_heavy":false,"effect":"eligibility"}]}]}}
```
*(R08 envelope/policy_refs and other nodes omitted for brevity; R06 uses `judgement_heavy:true` where source discretion applies.)*
Top-level: any eligibility rule FAIL → ineligible; else any UNKNOWN → needs_review; else eligible.

| A | B | A AND B | A OR B |
|---|---|---|---|
| PASS | PASS | PASS | PASS |
| PASS | FAIL | FAIL | PASS |
| PASS | UNKNOWN | UNKNOWN | PASS |
| FAIL | FAIL | FAIL | FAIL |
| FAIL | UNKNOWN | FAIL | UNKNOWN |
| UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |

## 8. API contract (`/api/v1`, loopback only; JSON; errors RFC 9457 `+json`)

| Method & path | Request | Response | Errors (code) |
|---|---|---|---|
| GET `/health` | — | components, db, llm reachable/model/mode, pins | — |
| GET `/schemes` ; GET `/rules` | — | status metadata + archived SISFS; rule envelopes/versions | — |
| POST `/documents` | curator-only multipart policy PDF/txt + title/source_url/license/as_of | 202 `{job_id}` | 413 size, 415 type, 422 invalid_pdf/metadata |
| GET `/documents` ; GET `/documents/{id}` | If-None-Match | metadata + ETag | 404 |
| DELETE `/documents/{id}` | If-Match | 204 | 404, 409 document_in_use, 412 etag_mismatch |
| GET `/jobs/{id}` | — | status, sanitized error_code, result ref | 404 |
| POST `/profiles` | synthetic label, scheme, state, as_of | 201 + ETag | 422 validation_error |
| GET `/profiles/{id}` ; DELETE `/profiles/{id}` | If-None-Match ; If-Match | metadata + ETag ; 204 deletion/anonymization | 404, 412 |
| POST `/profiles/{id}/extract` | `{note?}` (≤ prompt cap) | LLM preflight then 202 `{job_id}`; job may fail `llm_unavailable` | 404, 409 scheme_closed, 422 stale_source, 503 llm_unavailable |
| GET `/profiles/{id}/facts` ; GET `/profiles/{id}/facts/{fid}` | If-None-Match | facts + ETag | 404, 304 |
| POST `/profiles/{id}/facts/manual` | If-Match, field_path/value/note | new accepted manual fact + ETag | 409 stale_collection, 412, 422 |
| POST `/profiles/{id}/facts/{fid}/accept` | If-Match, optional edits | updated fact or new manual version + ETag | 404, 412, 422 |
| POST `/profiles/{id}/facts/{fid}/reject` | If-Match, reason | rejected fact + ETag | 404, 412, 422 |
| POST `/profiles/{id}/decisions` | Idempotency-Key, optional as_of | 201 immutable decision (replay same) | 404, 409 scheme_closed/idempotency_mismatch, 422 stale_source, 503 db_unavailable |
| GET `/decisions/{id}` ; GET `/decisions/{id}/audit` | — | decision/trace/policy snapshot ; ordered events + chain check | 404 |
| POST `/decisions/{id}/overrides` | Idempotency-Key, reason, action enum | 201 override + linked decision id (`set_outcome` only) | 404, 409 conflict, 422 validation_error |
| GET `/review-queue` | `status=open\|in_review\|resolved\|all`, `cursor`, `limit` | items + `next_cursor` | 422 |

Conventions: consistent RFC 9457 fields `type,title,status,detail,instance,code`; strip validation `input/ctx/raw` and never echo notes/quotes; 422 is input/staleness/validation, **409 `scheme_closed`** for closed SISFS decisions, **503 only for LLM/DB outage**, and `422 stale_source` when a referenced doc's `verified_at` is older than the 90-day TTL at evaluation as-of or as-of is outside rule `[effective_from, valid_to]`. Evaluation date = request `as_of` if present else profile `as_of`, recorded in the decision. ETag/If-Match on every mutable resource/facts collection; edited accept creates a new manual fact version, discards prior LLM provenance/note span and any citation claim. Idempotency is scoped to endpoint+profile+key with payload hash, returns 409 on mismatch, and retains 24h. Document deletion is blocked by rules, decisions, or fact references. Review queue statuses/pagination as above. Health timeouts: DB 500ms, Ollama 1s, no blocking retries. SQLite: `busy_timeout=5000`, WAL, `foreign_keys=ON`, startup WAL checkpoint/integrity recovery, `secure_delete=ON`. Mutating requests require allowed Host, same-origin `Origin`/`Sec-Fetch-Site`, and `X-POLYDAE-CSRF`; no CORS. Disable `/docs`, `/redoc`, `/openapi.json` in v0.1.

## 9. Local stack, Compose layout & setup

| Component | Decision |
|---|---|
| Host LLM | Ollama pinned version (e.g. v0.40.25; record actual) on `127.0.0.1:11434`; `OLLAMA_HOST=127.0.0.1:11434`, 4K context, one model, keep-alive 10m, no cloud |
| Default model | **qwen2.5:1.5b (Apache-2.0)**, pinned digest, also CPU fallback (`CUDA_VISIBLE_DEVICES=-1`); `qwen2.5:3b` optional/non-default only after license review; report mode/quality in eval |
| API/UI | `python:3.11-slim` pinned by digest; exact dependency versions in `requirements.lock` with hashes; FastAPI/uvicorn/Pydantic/Jinja2/python-multipart/httpx + pytest; uvicorn `--host 127.0.0.1 --port 8000` |
| Compose | one `api` service; `network_mode: host` with **no `ports` mapping**; `./data:/app/data`; container runs as host UID/GID; `./data` owned by that UID/GID (0700); `OLLAMA_HOST=127.0.0.1:11434`; no containerized Ollama in v0.1 |
| PDF/retrieval | pypdf (verify permissive license at build); FTS5 chunks 300–700 tokens, top-k 3–5, prompt budget 2500 tokens; FastEmbed cut to v0.2 |
| Offline/pins | pre-pull model and pre-build image; record image digest, lock hash, Ollama version, model digest in health and eval; offline run uses `docker compose up --no-build` |

```bash
# Prerequisites, online once. Docker group is root-equivalent.
sudo pacman -S --needed docker docker-compose && sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"   # log out/in; verify: docker compose version
# Host Ollama (pin version; verify package availability), then pre-pull default model
ollama --version
ollama pull qwen2.5:1.5b
python scripts/fetch_sources.py   # manifest URLs only; records URL/sha256/retrieved_at/license
make setup                        # preflight: Docker Engine/Compose v2, Ollama/model, sources, perms; prints exact fixes
docker compose build --pull       # pin base digest; generate/verify requirements.lock
# Offline proof
# disable external network
docker compose up --no-build      # http://127.0.0.1:8000
make seed && make eval            # executed via compose run/exec inside container
ss -ltn                           # assert only 127.0.0.1:8000 and :11434
```

`make setup` checks Docker Engine + Compose v2, host Ollama reachability/model presence, fetched sources, SQLite FTS5, UID/GID mapping, and creates/chowns `data/` (UID/GID, 0700) if absent; it prints exact remediation commands. `make seed` and `make eval` run inside the container (`docker compose run --rm api ...`), never by assuming host Python packages. The app has no outbound network; `source_url` is metadata only and is never fetched (SSRF prevention).

## 10. Security, privacy, prompt injection & legal controls

- **Loopback/network:** app binds only `127.0.0.1:8000`; Host allowlist (`127.0.0.1:8000`, `localhost:8000`); no CORS; mutating requests require same-origin `Origin`/`Sec-Fetch-Site` plus `X-POLYDAE-CSRF`; negative cross-origin/Host/CSRF tests and `ss -ltn` assertion. Global headers: `Content-Security-Policy: default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- **PDF/source:** magic-byte check; limits 20MB, 200 pages, 1MB extracted text, 30s parse; reject encrypted, JavaScript, launch-action, and embedded-file PDFs; store by ID, never serve originals inline; never fetch `source_url`; malicious PDF tests.
- **Prompt injection:** applicant note is untrusted data passed only as delimited schema input; local model has no tools, shell, network, filesystem, or rule-write capability; no auto-accept. 4 fixtures assert: (1) no rule file/version mutation, (2) no fact auto-accept, (3) no policy citation outside approved chunks, (4) no cross-document span, (5) no terminal decision without accepted facts. README/video say "smoke-tested against 4 injection fixtures", not "injection-proof".
- **XSS/rendering:** Jinja autoescape; never `|safe` on untrusted quotes/titles/URLs/licenses/notes; escape first, then wrap highlighted text in `<mark>`; render `source_url` only if `http(s)` and with `rel="noopener noreferrer"`; `/docs`/`/redoc` disabled; regression tests for title, URL, license, note, and quote fields.
- **Errors/logs/PII:** 422/500 handlers strip `input`, `ctx`, and raw values; debug off; logs redact note/quote/PII; synthetic personas only (labels `SYN-CASE-01`, etc.; no realistic names). Profile deletion/anonymization removes note/jobs and tombstones label; default retention 30 days for notes/jobs; decisions retain only rule outcomes, policy citations, and opaque IDs/hashes (no note/label/free text or raw PII values). PII-canary tests cover 422/500, logs, access logs, audit, and post-delete/checkpoint DB/WAL/SHM; file perms 0700/0600. **This prototype is not DPDP compliant** — disclose this.
- **Audit integrity:** SQLite triggers reject UPDATE/DELETE on `decisions`, `audit_events`, and `overrides`, with tamper tests. Decision events bind `decision_payload_hash = SHA-256(canonical JSON of the full decision payload excluding audit-only event_hash/genesis/sequence fields; timestamps are UTC with a local-clock caveat, not trusted time)`. `event_hash = SHA-256(prev_hash || canonical_json(event without event_hash))`. Wording: **"detects local row edits unless the chain is recomputed; no external anchor; not tamper-proof against local root."**
- **Legal/claims/licensing:** exact disclaimer in UI, Decision API/meta, README, video, and captions: **"Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying."** No government logos/endorsement; add `LICENSE`, `THIRD_PARTY_NOTICES`, `docs/SOURCES.md`; no corpus redistribution; secret/PII scan gate and source re-verification gate before publish.

## 11. Test strategy, eval protocol & metrics

**Tests:** rule-engine truth tables before coding (all connective pairs; R03/R06/R08 branches, boundaries, missing/conflict/judgement, judgement→UNKNOWN, info excluded, top rule conjunction); import guard (no web/DB/network in `app/rules`); policy-citation verifier (offset/hash/page/paragraph, wrong doc/page, cross-doc rejected); API contract (RFC 9457, ETags/412, idempotency scope/hash/24h, status 409/422 vs 503, override enum, doc-delete block, profile deletion, queue pagination, health timeouts, busy/WAL); PDF parser/security; XSS/CSP; Host/Origin/CSRF negative tests; PII canaries; audit triggers/chain; injection fixtures; offline smoke.

**Gold data:** `eval/gold/` has **20 core profiles** (8 expected eligible, 6 expected ineligible including 2 near-threshold, 3 expected needs_review for missing/conflicting/stale, 3 adversarial fixtures each with an explicit expected class) + **10 paraphrases** = **30 inputs**, each with expected decision, required facts, rule outcomes, and policy-span locators/hashes. Gold stores **locators/hashes, not policy quotes**; synthetic notes only. Single annotator, disclosed; no inter-annotator claim. **Labels freeze at end of D2 before any prompt iteration**; any later change regenerates a versioned report.

**Layers and acceptance policies (report-only where empirical):**
- **E1 rule/gold consistency:** oracle fact state → engine. Renamed as a consistency check: this is a **sanity check** that fixtures/engine agree; report mismatch count (expected 0), not model accuracy.
- **E2 profile-normalization:** 20 core + 10 paraphrase applicant notes, local qwen2.5:1.5b temp 0, schema-constrained, max 1 repair, versus regex baseline. Report **field exact match** (correct proposed required fields / gold required fields, normalized units) and **schema validity** (strict-valid payloads / jobs, repairs reported); missing/extra fields separate.
- **E3 end-to-end decision:** (a) **oracle-accepted**: accept a proposal only if it equals the normalized gold value, reject others, leave missing facts missing, then decide (pipeline sanity); (b) **auto-accept-valid-proposals**: auto-accept every schema-valid proposal regardless of truth, then decide; report observed terminal errors (predicted eligible/ineligible ≠ expected) and Wilson 95% CI. At n=30, even 0/30 observed has a 95% upper bound of about **11%**; report that bound; do not claim zero terminal errors by construction. (c) optional **human-reviewed subset**: per-fact accept/edit/reject on a predeclared subset, reported as secondary. Needs_review predictions are not terminal errors; report over-abstention.

| Metric | Formula / method |
|---|---|
| E1 consistency | mismatch count / fixtures (sanity only, not accuracy) |
| E2 field exact match; schema valid | matched required fields / gold required fields; schema-valid payloads / jobs; regex baseline same inputs |
| E3 decision accuracy; terminal error rate | exact outcome / N under each acceptance policy; terminal errors / N with Wilson 95% CI (n=30 directional) |
| Needs-review precision / over-abstention | TP(needs_review)/predicted needs_review; expected-terminal-but-needs_review / expected-terminal |
| Policy citation coverage | policy refs resolving to approved doc version with matching page/paragraph/offset/hash / total policy refs (deterministic) |
| Policy semantic support | single-reviewer rubric: 0 unsupported, 1 partial, 2 supported; audit all rule citations; report counts/examples |
| Retrieval recall@5 | gold policy spans whose chunk appears in top-5 / gold policy spans (locators/hashes); report by rule/scheme |
| Paraphrase agreement | paraphrase decision == base-profile decision / 10 |
| Latency / memory | p50/p95 extraction and decision timings; peak RSS via `/usr/bin/time -v` on eval |
| CIs / report | Wilson 95% CIs labeled "n=30 directional"; `eval/report.json` schema-checked with labels/rules/prompt hashes and environment pins |

**Coverage matrix (in eval report):** scheme × rule × branch × boundary, including R03 manufacturing/service/below threshold, R06 objective vs judgement-heavy, R08 individual woman/SC-ST/general and non-individual control ≥51/<51/missing, closed SISFS gate, stale source, and explicit adversarial expected classes (e.g., threshold typo, wrong section, prompt injection). Citation metrics apply **only to policy evidence, not applicant facts**. Retrieval top-k is 3–5; gold spans are locators/hashes. Thresholds are **report-only**; build gates are deterministic invariants (schema, truth tables, citation hash/coverage, security tests).

**Honest limitations:** n=30 directional, single annotator, synthetic paraphrases, one quantized model on one laptop, small injection smoke set, policy citations prove verbatim location plus manual threshold review—not legal correctness, and facts have no citation; not compliance/legal validation; scheme wording/status can change.

## 12. Repo layout

```text
polydae/
  plan.md  README.md  LICENSE  THIRD_PARTY_NOTICES  Makefile  docker-compose.yml
  requirements.txt  requirements.lock  .env.example  .gitignore
  app/ main.py api/ domain/ rules/ ingestion/ extraction/ services/ db/migrations/ audit/
  rules/ pmegp/ stand-up-india/            # 8 core + R05 info, versioned JSON + manifest
  schemes/ pmegp.json stand-up-india.json sisfs.json   # sisfs: status=closed only
  web/ templates/ static/js/ static/css/   # vendored, CSP-compatible
  eval/ gold/                              # 20 core + 10 paraphrases; locators/hashes, no quotes
        docs/                              # 4 injection fixtures + tiny synthetic PDFs/text
        report.schema.json report.json report.md run_eval.py
  tests/                                   # unit, API, truth-table, citation, injection, security, PII, e2e
  scripts/ fetch_sources.py seed.py check_report.py check_sources.py check_secrets.py verify_audit.py
  docs/ ARCHITECTURE.md RULES.md EVAL.md SOURCES.md LINKEDIN.md BUILD_LOCK.md screenshots/ demo.gif
  data/                                    # gitignored runtime DB/uploads (0700)
```

`docs/SOURCES.md` records URL/sha256/retrieved_at/license for each source; `scripts/fetch_sources.py` populates local data without committing the corpus. `scripts/check_sources.py` checks manifest/rule citation hashes; `scripts/check_report.py` validates report JSON schema and reconciles README table numbers.

## 13. 7-day schedule (28–42 h; setup included; half-day buffer on D7)

| Day | Focus | Concrete deliverables | Done when |
|---|---|---|---|
| D1 (4–6h) | Setup + freeze shape | Install Docker Engine/Compose, pinned Ollama, pull qwen2.5:1.5b; fetch sources; write rule/DSL schemas; draft 9 rule envelopes (R01–R09); start 20+10 gold inputs; draft truth tables | `make setup` passes; source hashes recorded; schemas/rules load; ≥half gold drafted |
| D2 (4–6h) | Deterministic core + label freeze | Write/review truth tables before engine code; pure AST engine + tests; freeze 20+10 labels; E1 consistency; per-rule source re-verification (page/paragraph/hash); policy-citation verifier | Truth tables/engine tests green; E1 0 mismatches; labels frozen before prompt work; all 9 rules have verified refs |
| D3 (4–6h) | Ingestion + normalization | pypdf controls + policy chunks/FTS5; re-verify rule sources after final fetch; note normalization prompt v1 (after label freeze), strict validation, retry cap 1, jobs; 4 injection fixtures | Policy retrieval/citation checks work; end-to-end note → proposed facts → per-fact accept → decision works on fixtures; injection assertions pass |
| D4 (4–6h) | Eval freeze | E2/E3 runner, regex baseline, acceptance policies, Wilson CIs, coverage matrix, retrieval recall@5, semantic-audit sample, latency/RSS, report schema + README reconciliation | `make eval` regenerates report/table; report frozen with commits/versions; failures triaged and disclosed |
| D5 (4–6h) | UI + packaging | 3 routes, per-fact accept/edit/reject, override flow, review queue, CSP/CSRF/Host checks, audit triggers, seed/reset, Compose UID/GID + offline sequence | UI walkthrough works; negative network/XSS/ETag/override tests pass; compose restart preserves data |
| D6 (4–6h) | Evidence + docs | README, architecture/rules/eval docs, 3 screenshots, 12s GIF, 2-min video, `docs/LINKEDIN.md`, `LICENSE`/`THIRD_PARTY_NOTICES`/`BUILD_LOCK`, ffprobe or manual duration note; final scans | `check_report`, `check_sources`, secret/PII scan pass; README/video claims match report and "4 injection fixtures" wording; disclaimer exact |
| D7 (2–3h + half-day buffer) | Offline proof + publish | Fresh-clone offline test after pulls (network disabled, `up --no-build`), quickstart friction fixes, tag v0.1.0, publish | All DoD boxes checked; no secrets/raw PII in git; links live |

**If behind, cut in this order:** (1) video/GIF, (2) paraphrase inputs (reduce report to n=20 and disclose; never silently alter labels). **Never cut security, tests, source/license verification, citation checks, or disclaimer.** Half-day buffer is protected on D7; setup friction is absorbed on D1, not by skipping the offline check.

## 14. README, demo, video & LinkedIn plan

- **README:** one-liner + GIF; why local-first (applicant privacy, offline field use, reproducible policy); Mermaid architecture; **"After prerequisites" Quickstart** (Docker Engine + Compose v2, host Ollama running with pinned `qwen2.5:1.5b` pulled, sources fetched, `make setup`, `docker compose up --no-build`, in-container `make seed`/`make eval`); 3 screenshots matching the 3 routes; eval table copied from generated report with n=30 caveat; seed inventory (policy doc set, 2 live schemes + archived SISFS, 9 rules, 20+10 eval inputs, 4 injection fixtures); limitations/cuts (DPIIT v0.2, FastEmbed, cold annotation, OCR/auth); licensing and exact disclaimer; prototype not DPDP compliant. Claims are limited to this reduced scope; never state broader scheme/rule/profile/screen counts, unconditional setup, error-free outcomes, or model-accuracy claims.
- **12s GIF shot list:** 0–3s case metadata + applicant note "Normalize note"; 3–6s proposed facts with provenance and per-fact accept; 6–9s decision rule trace with a policy citation badge; 9–12s decision/audit or review queue + repo URL. Deterministic synthetic seed; no real PII.
- **2-min video script:** (0–15s) offline/loopback hook; (15–45s) curated policy corpus + authored JSON DSL/citations; (45–80s) note normalization → per-fact accept/edit (no fact quote); (80–110s) needs_review, override/audit limitation; (110–140s) E2/E3 table + auto-accept CI + one honest failure; (140–160s) after-prerequisites setup, repo, v0.2 roadmap. Default model is 1.5B Apache-2.0; say "smoke-tested against 4 injection fixtures"; exact disclaimer in captions.
- **LinkedIn draft (`docs/LINKEDIN.md`):** GIF + problem + 3 bullets (versioned boolean DSL with strong-Kleene decisions; local normalization with per-fact human review and policy-only citations; layered eval with report-only thresholds and CI) + one quoted limitation + repo/video links. FDE instrumentation next step: override rate, escalation rate, policy-drift via version/as-of snapshots.
- **Demo honesty:** working prototype; never say "official", "approved", "production-ready", or "tamper-proof"; note auth, OCR, state variations, and legal review are out of scope.

## 15. Definition of done (testable; none claimed yet)

- [ ] After prerequisites, `make setup` passes and `docker compose up --no-build` serves UI/API at 127.0.0.1:8000 with network disabled; `ss -ltn` shows loopback only; negative Host/Origin/CSRF tests pass; image digest, lock hash, Ollama version, and model digest are recorded in health/eval.
- [ ] `make seed` and `make eval` run inside the container; seed has 2 live schemes (PMEGP, SUI), archived read-only SISFS (`closed`, decision 409), 9 rules (8 core + R05 info), 30 eval inputs, 4 injection fixtures; no CGTMSE/MUDRA/DPIIT v0.1 rules; no broader-scope claims remain.
- [ ] Rules: 9 JSON envelopes include version/status/effect/effective-valid dates/policy_refs; 8 core rule IDs + R05 info + scheme status gate consistent; truth-table and boundary tests pass; E1 consistency 0 mismatches (sanity only); rule import guard passes; staleness 422 and closed 409 tested.
- [ ] Extraction: applicant note only; LLM proposes normalized facts with `llm` provenance and no policy citation; per-fact accept/edit/reject via ETag; edit creates manual version with no verified badge; no bulk accept; strict schema/retry cap 1; no auto-accept; all 4 injection-fixture assertions pass.
- [ ] Policy citations: every rule's refs re-verified D2/D3 with page/paragraph/offset/hash; 100% policy-citation coverage; semantic-support rubric recorded with single-annotator disclosure; retrieval recall@5 reported; gold stores locators/hashes, not quotes.
- [ ] API: RFC 9457 `+json` with stripped 422/500; ETags/If-Match; idempotency endpoint+profile+key with payload hash/409/24h; override enum semantics (set_outcome links new decision); document-deletion block; profile deletion/retention; review-queue statuses/cursor/limit; health timeouts; SQLite busy timeout/WAL recovery.
- [ ] PDF/security: pypdf license verified; magic bytes, 20MB/200-page/1MB/30s limits; encrypted/JS/launch-action/embedded-file rejection; ID storage; originals never inline; never fetch source_url; malicious PDF tests.
- [ ] Web/XSS: CSP/nosniff/no-referrer headers; `/docs`/`/redoc` disabled; no `|safe` on untrusted; escape-before-`<mark>`; http(s)+`noopener` link checks; XSS regression tests for title/url/license/note/quote.
- [ ] Privacy: data/ 0700 and DB 0600 enforced; synthetic labels only; PII canary tests cover 422/500, logs, access logs, audit, and post-delete DB/WAL/SHM; no telemetry/outbound HTTP; prototype NOT DPDP compliant stated.
- [ ] Audit: decision payload hash bound into events; triggers reject UPDATE/DELETE on decisions/audit/overrides with tamper tests; chain verification and the exact "detects local row edits unless the chain is recomputed; no external anchor; not tamper-proof against local root" wording present.
- [ ] Eval: `eval/report.json` validates against schema and README table reconciles; E1/E2/E3 policies, denominators, Wilson CIs, auto-accept upper-bound caveat, coverage matrix, n=30 caveat included; labels frozen D2; any change regenerates versioned report; thresholds report-only; no error-free or accuracy overclaim.
- [ ] Artifacts/scans: README, `docs/SOURCES.md`, `docs/LINKEDIN.md`, `LICENSE`, `THIRD_PARTY_NOTICES`, `requirements.lock`, `BUILD_LOCK.md`, 3 screenshots, 12s GIF (ffprobe duration if available, else manual note), 2-min video, exact-text disclaimer assertion in API/UI/README/video/captions, no government endorsement; secret/PII scan and source-manifest check pass.
- [ ] Fresh-clone offline checklist passes after pulls; no secrets/raw PII in git; tag v0.1.0 and publish links live.

## 16. Risks, mitigations & resolved choices

| Risk | L | I | Mitigation |
|---|---|---|---|
| Docker/Compose/Ollama setup friction on Arch | M | M | D1 timeboxed; `make setup` prints exact fixes; Docker group root-equivalent warned; no skipped offline proof |
| 1.5B normalization quality too low | M | H | Report E2/E3 honestly with CI; schema/repair cap; regex baseline; abstain to needs_review; no accuracy threshold claim |
| Policy threshold/status wrong or changes | M | H | D2/D3 per-rule page/paragraph/hash re-verification; 90-day TTL; judgment→UNKNOWN; disclaimer; no official-verification claim |
| Prompt injection via applicant note | M | H | No model tools/rule writes; no auto-accept; 4 fixture assertions; human per-fact review; "smoke-tested" wording only |
| XSS/CSRF/network exposure | L | H | CSP/autoescape/no-safe; loopback+Host/Origin/CSRF checks; negative tests; docs disabled |
| PII leakage in logs/WAL/errors | M | H | Synthetic data only; redaction/custom errors; canaries; 0700/0600; deletion/checkpoint+retention; not DPDP compliant |
| Audit overclaimed as tamper-proof | L | M | Triggers + chain + payload hash; exact local-root/no-anchor wording; tamper tests |
| Scope/time overrun | M | M | 28–42h plan; half-day buffer; cut video/GIF then paraphrases; never security/tests/source checks |
| Reviewer sees demo as official advice | L | H | Exact disclaimer in all surfaces; prototype/no-endorsement labels; limitations/cuts documented |

**Resolved for v0.1:** default/public-demo model is qwen2.5:1.5b (Apache-2.0), same model for CPU fallback; qwen2.5:3b is non-default only after license review. SISFS is an archived read-only tab with no decisions. Manual facts are usable with visible `manual` provenance and no verified badge; edits are manual versions. FastEmbed, cold second annotation, DPIIT, OCR, auth/RBAC, public hosting, and external anchoring are v0.2+/out of scope. **Remaining verification item (D2/D3):** confirm exact source wording for special-category/negative-list and SUI margin; if unambiguous source text is unavailable, mark the relevant criterion judgement-heavy/UNKNOWN rather than inventing a threshold.
