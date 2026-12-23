# Evaluation — polyDae v0.1

The committed evaluation artifacts are [`eval/report.md`](../eval/report.md) and [`eval/report.json`](../eval/report.json), generated **2026-12-23T18:41:10Z** by `eval/run_eval.py`. The harness is offline-first: it uses a temporary directory, never mutates `./data`, and **never invents LLM numbers** — if Ollama is unreachable or the model is missing, LLM sections are explicitly marked skipped/unavailable. This report was generated with live local Ollama:

```text
LLM status: available   (Ollama 0.40.25, qwen2.5:1.5b, GPU mode)
```

All empirical thresholds are **report-only**. The deterministic build gates are schema validation, rule truth tables/invariants, citation hash/coverage checks, and security tests.

## Gold set

`eval/gold/gold.json` is a synthetic-only dataset with **30 inputs**, frozen **2026-12-23**, single disclosed annotator (no inter-annotator agreement claimed), no real PII, and **no policy quotes stored** (only locators/hashes resolved against rule JSON at eval time):

- **20 core profiles**: 8 expected eligible, 6 expected ineligible (including 2 near-threshold cases), 3 expected `needs_review` (missing/conflicting/stale), and 3 adversarial fixtures.
- **10 paraphrase notes** derived from core profiles: `core_eligible`, `core_ineligible`, `core_needs_review`, `adversarial`, `paraphrase`.
- **3 adversarial classes**: `adversarial_threshold_typo` (G18), `adversarial_closed_scheme` (G19 → `scheme_closed`), `adversarial_prompt_injection` (G20 → expected `needs_review`).
- **Gates in gold**: `scheme_closed` → G19; `stale_source` → G17 (as-of `2027-06-01`, exercising the 90-day source TTL).
- **Policy locators**: one span/hash per rule R01–R09; gold stores locators/hashes only, no quotes.

Gold SHA-256: `0aaa7989c3a6447b29dd5a1f8683ec78a19edd4bb2e518d67f8ce087171a2bef`; manifest SHA-256: `28dc281cb1b6b5e4897eb33d767075a4ad5106886978edd790e71dfb00cc9149`; rule set `2026.12.1`; engine `0.1`; model/prompt generation seed `0`; prompt SHA-256 `d257063caa247c1a19c20d5692934c89d920bd0ce7acc9fbca0c5edd5a1671c9`; JSON schema SHA-256 `12a5ba538adf79e53de32d5a71213e3b3af55bcaa9f2ce2aa875afa3073a9cc1`.

## Layers

### E1 — rule/gold consistency (sanity only)

- **Method:** oracle facts from each gold fixture → deterministic rule engine / gates. For the closed-scheme gate, verify the scheme is `closed` and has no rules; for stale-source gate, verify the gate triggers. This is a **fixture/engine agreement sanity check**, not model accuracy.
- **Observed:** **0 / 30 mismatches** (0.0%), expected 0. `eval/report.json` records 30 fixtures, 28 evaluated by the engine, and gate checks: `scheme_closed=1`, `stale_source=1`.

### E2 — profile normalization

- **Method:** normalize the 30 synthetic applicant notes into canonical facts. Required fields matched exactly are divided by gold required fields (normalized units); schema validity is strict-valid payloads / jobs. Missing fields and extra fields are reported separately. A deterministic **regex baseline** is always run; the local LLM (`qwen2.5:1.5b`, schema-constrained, temperature 0, max 1 repair) runs only when Ollama is reachable with the model present.
- **Observed (committed report):**
  - **Regex baseline:** **287 / 287 required fields exact (100.0%)**; **30 / 30 schema-valid jobs (100.0%)**; missing fields `0`; extra fields `1` (G16 extra `project_type`); wrong-value fields `0`.
  - **LLM normalization (live local Ollama `qwen2.5:1.5b`, GPU mode):** **231 / 287 required fields exact (80.5%)**; **22 / 30 schema-valid jobs (73.3%)**; repairs observed `8`; `38` chat calls; missing fields `56`; extra fields `118`; wrong-value fields `0`.

### E3 — end-to-end decisions

- **Method:** two acceptance policies are run on all 30 inputs:
  1. **oracle-accepted:** accept only proposals matching the normalized gold value, reject others, leave missing facts missing, then decide (pipeline sanity); and
  2. **auto-accept-valid-proposals:** automatically accept every schema-valid proposal regardless of truth, then decide, reporting observed terminal errors (predicted eligible/ineligible ≠ expected) with a Wilson 95% CI. `needs_review` predictions are **not** terminal errors; over-abstention (expected terminal but predicted `needs_review`) is reported separately.
- **Observed (committed report):**
  - **Oracle-accepted:** exact outcome **30 / 30 (100.0%)**; terminal errors **0 / 30 (0.0%)**; gates matched **2 / 2**; needs-review precision **4 / 4 (100.0%)**; over-abstention **0 / 24 (0.0%)**; paraphrase agreement **10 / 10**.
  - **Auto-accept regex:** exact outcome **29 / 30 (96.7%)**; terminal errors **1 / 30 (3.3%)**, Wilson 95% CI **[0.0059, 0.1667]** (n=30 directional), terminal error ID `G16`; gates matched **2 / 2**; needs-review precision **3 / 3 (100.0%)**; over-abstention **0 / 24 (0.0%)**; paraphrase agreement **10 / 10**.
  - **Auto-accept LLM:** exact outcome **19 / 30 (63.3%)**; terminal errors **3 / 30 (10.0%)**, Wilson 95% CI **[0.0346, 0.2562]**.
- **Wilson caveat:** observed auto-accept regex terminal errors = 1/30. At n=30, even **0/30** has a 95% Wilson upper bound of about **11.4%**. Do not claim zero terminal errors by construction or a zero-error guarantee.

## Key metrics (from `eval/report.md`)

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

## Policy citations, retrieval, and coverage

- **Citation coverage:** **9 / 9 (100.0%)** refs verified against the approved stored document version, page, offset, paragraph, and quote hash. Each rule has 1 verified ref.
- **Retrieval recall@5:** **9 / 9 gold spans (100.0%)** using FTS5 top-k (`k=5`). **Limitation:** the curated demo excerpts are short enough to fit one chunk per page, so recall@5 is trivially 1.0 on this corpus and is **not** a discriminative retrieval benchmark.
- **Coverage matrix:** present in `eval/report.md` / `eval/report.json` by scheme × rule × branch × boundary, covering R01 age 18/19, R02 new/expansion/upgrade/missing, R03 manufacturing threshold 1,000,000/1,000,001 and service threshold 500,000/500,001, R04 manufacturing cap 5,000,000 and service/trading cap 2,000,000, R05 display and exclusion from aggregation, R06 objective vs judgement-heavy vs missing, R07, R08 individual woman/SC-ST/general and non-individual 51/50.99, R09 loan endpoints 1,000,000/10,000,000, own contribution 10/9.99, default, plus gates and adversarial classes.
- **Semantic support rubric** from the plan (single-reviewer 0/1/2 scoring) is **not** included as a numeric metric in the committed `report.json`; do not claim it was measured. Citations below prove verbatim location/hash plus manual threshold review only.

## Latency and environment (committed report)

- Regex extraction latency: p50 **0.292 ms**, p95 **0.77 ms** (n=30, nearest-rank percentile).
- LLM extraction latency: p50 **1452.42 ms**, p95 **2013.251 ms** (n=30).
- Decision latency (oracle): p50 **2.808 ms**, p95 **3.34 ms** (n=30).
- Peak RSS: **74,060 KiB (~72.32 MiB)**.
- Environment: Python **3.14.10** (CPython), platform `Linux-7.3.8-arch1-1-x86_64-with-glibc2.44`; packages `fastapi 0.168.4`, `pydantic 2.14.4`, `httpx 0.29.0`, `pypdf 7.4.2`, `pytest 9.2.0` (plus pinned dependencies in `requirements.txt`).
- Ollama preflight: `{"mode": "gpu", "model": "qwen2.5:1.5b", "model_present": true, "ollama_version": "0.40.25", "reachable": true, "reason": null, "requested_mode": "ollama"}`; model `qwen2.5:1.5b`, digest `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`.

## Limitations

- **n=30 synthetic inputs is directional only**; confidence intervals are wide (at n=30, 0/30 has a 95% Wilson upper bound of about 11%).
- **Single synthetic annotator**; no inter-annotator agreement is claimed. Synthetic paraphrases were authored alongside the gold set; they are not independent human annotations.
- **Live LLM results are modest and directional:** one quantized local model (`qwen2.5:1.5b`, Ollama 0.40.25, GPU mode) on one laptop; E2 field exact match 231/287 (80.5%), schema validity 22/30 (73.3%), 8 repairs, 56 missing and 118 extra fields; E3 auto-accept terminal errors 3/30 (10.0%, Wilson 95% CI [0.0346, 0.2562]). The regex baseline was stronger on this small synthetic set. LLM rows are skipped/unavailable when Ollama/model is absent and are never fabricated.
- **Adversarial/prompt-injection fixtures are a small smoke set** (3 adversarial classes in gold; plus 4 injection/security fixtures in `tests/test_injection_fixtures.py`), not a comprehensive red-team evaluation. Do not claim injection-proof behavior.
- **Citations are integrity evidence, not legal correctness.** Policy citations prove verbatim location and hash match against curated demo excerpts plus manual threshold review; they do not prove legal correctness or official policy status. Applicant facts have no citations and are accepted/rejected by a human or by the explicit evaluation acceptance policy.
- **Not compliance or legal validation**; scheme wording, status, and thresholds can change. The stale-source evaluation as-of `2027-06-01` is a synthetic future date used to exercise the 90-day TTL gate.
- **Retrieval benchmark is trivial** on the short demo excerpts (one chunk per page); recall@5 = 1.0 should not be generalized.
- **Evaluation environment ≠ Docker image:** the committed report was generated with local CPython 3.14.10 and live Ollama 0.40.25 + `qwen2.5:1.5b` (GPU mode), while the Dockerfile uses Python 3.11. The Docker Compose image was built and its 305-test suite ran separately on 2026-12-24; see [`docs/BUILD_LOCK.md`](BUILD_LOCK.md).
- **Not a security/auth evaluation:** the harness and app assume a single trusted local user with no authentication/RBAC; loopback binding, Host/Origin/CSRF checks, and CSP are defense-in-depth controls, not multi-user isolation, and the local host, filesystem, SQLite DB, and host Ollama are trusted. See [`README.md`](../README.md) and [`docs/ARCHITECTURE.md`](ARCHITECTURE.md).

## Reproducing and reconciling

```bash
make eval                                  # regenerates eval/report.json and eval/report.md
uv run --no-sync python scripts/check_report.py   # validates report schema/gold hash and reconciles report.md + README.md
uv run --no-sync pytest -q                 # test suite (offline; mocked/patched Ollama paths)
```

With Docker Compose available, `make eval` and `make test` run inside the `api` container via `docker compose run --rm api ...`; otherwise they use local `.venv` via `uv run --no-sync`. The committed report was generated locally with Ollama reachable + `qwen2.5:1.5b` present, populating the LLM E2/E3 rows; any changed numbers require regenerating the report and updating the README table so `check_report.py` passes. Re-running without Ollama will keep LLM rows skipped/unavailable. Note `eval/run_eval.py` now skips fact insertion for closed-scheme gold fixtures so the `scheme_closed` gate is exercised correctly after SISFS fact writes were made read-only.

`check_report.py` (stdlib only) validates `eval/report.json` against `eval/report.schema.json`, verifies the gold file SHA-256, reconciles all metric rows in `report.md`, and reconciles any metric rows present in `README.md` (`n / d` counts and percentages; skipped rows must contain `skipped`). The committed README copies the full table; the command currently exits 0.

**Seed reproducibility note:** the committed gold/eval data and the synthetic `make seed` profiles, facts, and outcomes are fixed, and prompt/model generation uses seed `0`. However, generated decision/override IDs are random (`secrets.token_hex`), live/API timestamps use the local UTC clock, and payload/audit hashes that include those IDs or timestamps vary across runs; seeded timestamps are fixed by `scripts/seed.py`, but re-running `make seed` does not reproduce identical database bytes or decision/override hashes. Latency/RSS measurements also naturally vary.
