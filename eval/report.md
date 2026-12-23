# polyDae evaluation report

Generated: 2026-12-23T18:41:10Z

LLM status: **available**

Gold set: 20 core synthetic profiles (8 eligible, 6 ineligible including 2 near-threshold, 3 needs_review missing/conflicting/stale, 3 adversarial) + 10 paraphrase notes = 30 inputs. Single annotator (disclosed), synthetic labels only, no real PII, labels frozen 2026-12-23. All thresholds are report-only. n=30 is directional; this is not model accuracy or legal validation.

Gold SHA-256: `0aaa7989c3a6447b29dd5a1f8683ec78a19edd4bb2e518d67f8ce087171a2bef` · manifest SHA-256: `28dc281cb1b6b5e4897eb33d767075a4ad5106886978edd790e71dfb00cc9149` · rule set: `2026.12.1` · engine: `0.1`

## Key metrics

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

## E1 rule/gold consistency (sanity only)

- Fixtures: 30 (28 evaluated by the engine; gate checks: scheme_closed=1, stale_source=1)
- Mismatches: 0 (expected 0)
- This is a fixture/engine agreement sanity check, not model accuracy.

## E2 profile normalization

Regex baseline: 287 / 287 required fields exact (100.0%); schema-valid jobs 30 / 30; missing fields 0; extra fields 1; wrong-value fields 0.

LLM normalization: completed with local Ollama.

LLM: 231 / 287 fields exact; schema-valid jobs 22 / 30; repairs observed 8; chat calls 38; missing 56; extra 118; wrong-value 0.

## E3 end-to-end decisions

- Oracle-accepted: exact outcome 30/30 (100.0%); terminal errors 0/30; gates matched 2/2.
- Auto-accept regex: exact outcome 29/30 (96.7%); terminal errors 1/30 (Wilson 95% CI [0.0059, 0.1667]); gates matched 2/2.
- Auto-accept regex terminal error IDs: `G16`
- Auto-accept LLM: exact outcome 19/30; terminal errors 3/30 (Wilson 95% CI [0.0346, 0.2562]).

## Policy citations and retrieval

- Policy citation coverage: 9 / 9 refs verified against approved doc version, page, offset, paragraph, and quote hash (100.0%).
- Retrieval recall@5: 9 / 9 gold spans (100.0%). Limitation: Demo excerpts are short enough to fit in one chunk per page, so recall@5 is trivially 1.0 on this corpus and is not discriminative.

| Rule | Scheme | Spans | Hits@5 | Citation refs verified |
| --- | --- | --- | --- | --- |
| R01 | PMEGP | 1 | 1 | 1/1 |
| R02 | PMEGP | 1 | 1 | 1/1 |
| R03 | PMEGP | 1 | 1 | 1/1 |
| R04 | PMEGP | 1 | 1 | 1/1 |
| R05 | PMEGP | 1 | 1 | 1/1 |
| R06 | PMEGP | 1 | 1 | 1/1 |
| R07 | SUI | 1 | 1 | 1/1 |
| R08 | SUI | 1 | 1 | 1/1 |
| R09 | SUI | 1 | 1 | 1/1 |

## Coverage matrix (scheme x rule x branch x boundary)

| Rule | Scheme | Pass | Fail | Unknown | Declared branches |
| --- | --- | --- | --- | --- | --- |
| R01 | PMEGP | 18 | 2 | 0 | age>18 pass; age=18 fail; age missing/conflicting -> UNKNOWN |
| R02 | PMEGP | 16 | 3 | 1 | new pass; expansion fail; upgrade fail; missing/conflicting -> UNKNOWN |
| R03 | PMEGP | 18 | 0 | 2 | manufacturing >1000000 triggers education; manufacturing <=1000000 not triggered; service >500000 triggers education; service <=500000 not triggered; trading not applicable; missing cost -> UNKNOWN |
| R04 | PMEGP | 15 | 3 | 2 | manufacturing <=5000000 pass; manufacturing >5000000 fail; service/trading <=2000000 pass; service/trading >2000000 fail; missing cost -> UNKNOWN |
| R05 | PMEGP | 20 | 0 | 0 | informational general/woman/sc_st display; excluded from outcome aggregation |
| R06 | PMEGP | 17 | 2 | 1 | all clear pass; objective fail (family_availed/udyam) fail; judgement-heavy fail -> UNKNOWN; missing field -> UNKNOWN |
| R07 | SUI | 7 | 1 | 0 | age 19 pass; age 18 fail; first_time true pass; first_time false fail; missing -> UNKNOWN |
| R08 | SUI | 6 | 2 | 0 | individual woman pass; individual sc_st pass; individual general fail; non-individual >=51 pass; non-individual <51 fail; missing -> UNKNOWN |
| R09 | SUI | 6 | 2 | 0 | loan 1000000 and 10000000 inclusive pass; loan 999999 fail; loan 10000001 fail; own contribution 10 pass; own contribution 9.99 fail; default true fail; missing -> UNKNOWN |

Gates: scheme_closed -> G19; stale_source -> G17

Adversarial classes: adversarial_threshold_typo -> G18; adversarial_closed_scheme -> G19; adversarial_prompt_injection -> G20

- **R01_age_18_vs_19** (R01): age 18 FAIL; age 19 PASS (strictly above 18) Covered by: G09, G07, G13, P07, P05
- **R03_mfg_1000000_vs_1000001** (R03): manufacturing cost 1,000,000 not triggered; 1,000,001 triggers Class 8 requirement Covered by: G04, G05, P03
- **R03_service_500000_vs_500001** (R03): service cost 500,000 not triggered; 500,001 triggers Class 8 requirement Covered by: G02, G03, P02
- **R04_mfg_cap_5000000** (R04): manufacturing cost 5,000,000 inclusive PASS Covered by: G01, P01
- **R04_service_trading_cap_2000000** (R04): service/trading cost 2,000,001 FAIL; trading 2,000,001 near-threshold FAIL Covered by: G10, G18, P08
- **R08_promoter_51_vs_50_99** (R08): non-individual promoter 51% PASS; 50.99% FAIL Covered by: G08, G14, P06
- **R09_loan_1000000_10000000_inclusive** (R09): loan 1,000,000 and 10,000,000 inclusive PASS; 999,999 and 10,000,001 FAIL Covered by: G07, G08, G13, G14
- **R09_own_contribution_10_vs_9_99** (R09): own contribution 10% PASS; 9.99% FAIL Covered by: G07, G13, G14
- **R06_objective_vs_judgement_heavy** (R06): objective family-availed FAIL -> ineligible; judgement-heavy ambiguous -> UNKNOWN -> needs_review Covered by: G12, G20, P09
- **closed_SISFS_gate** (SISFS): SISFS status=closed -> scheme_closed gate, no rules evaluated Covered by: G19
- **stale_source_ttl_90d** (PMEGP): as_of 2027-06-01 exceeds 90-day source TTL -> stale_source gate Covered by: G17

## Latency and environment

- Regex extraction latency: p50=0.292 ms, p95=0.77 ms (n=30, nearest-rank percentile).
- LLM extraction latency: p50=1452.42 ms, p95=2013.251 ms (n=30).
- Decision latency (oracle): p50=2.808 ms, p95=3.34 ms (n=30).
- Peak RSS: 74060 KiB (~72.32 MiB).

- Python 3.14.10 (CPython); platform Linux-7.3.8-arch1-1-x86_64-with-glibc2.44; packages {'fastapi': '0.168.4', 'pydantic': '2.14.4', 'httpx': '0.29.0', 'pypdf': '7.4.2', 'pytest': '9.2.0'}.
- Ollama preflight: `{"mode": "gpu", "model": "qwen2.5:1.5b", "model_present": true, "ollama_version": "0.40.25", "reachable": true, "reason": null, "requested_mode": "ollama"}`; model qwen2.5:1.5b.

## Limitations

- n=30 synthetic inputs is directional only; confidence intervals are wide (at n=30, 0/30 has a 95% Wilson upper bound of about 11%).
- Single synthetic annotator; no inter-annotator agreement is claimed.
- Synthetic paraphrases were authored alongside the gold set; they are not independent human annotations.
- At most one quantized local model (qwen2.5:1.5b) on one laptop; LLM results are skipped/unavailable when Ollama or the model is absent and are never fabricated.
- Adversarial and prompt-injection fixtures are a small smoke set, not a comprehensive red-team evaluation.
- Policy citations prove verbatim location and hash match against curated demo excerpts plus manual threshold review; they do not prove legal correctness or official policy status.
- Applicant facts have no citations and are accepted/rejected by a human or by the explicit evaluation acceptance policy.
- Not compliance or legal validation; scheme wording, status, and thresholds can change.
- Demo excerpts are short (one chunk per page), so retrieval recall@5 is trivially 1.0 here and is not a discriminative retrieval benchmark.
- Stale-source evaluation as-of 2027-06-01 is a synthetic future date to exercise the 90-day TTL gate.
