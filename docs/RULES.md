# Rules — polyDae v0.1

Rules are **curated, manually authored JSON** under `rules/<scheme>/<id>.json`, loaded and validated at startup and before evaluation. They are never generated or modified from applicant notes, uploaded documents, or LLM output. v0.1 contains **9 rules** with common version **`2026.12.1`**: 8 eligibility rules (R01–R04, R06–R09) and 1 informational rule (R05, excluded from outcome aggregation). All active rule envelopes have `effective_from: 2026-12-23`, `valid_to: null`, `status: active`.

Schemes (`schemes/*.json`):

| Scheme | Name | Status | Effective from | Valid to | Rules |
| --- | --- | --- | --- | --- | --- |
| `PMEGP` | Prime Minister's Employment Generation Programme | active | 2023-12-07 | — | R01–R06 (R05 informational) |
| `SUI` | Stand-Up India | active | 2026-12-23 | — | R07–R09 |
| `SISFS` | Startup India Seed Fund Scheme | **closed** | 2021-04-01 | 2026-05-31 | none (archived read-only at UI and API; extraction, decisions, and fact writes return `409 scheme_closed`) |

## R01–R09

All criteria are evaluated on **accepted facts only**; missing required fields produce `UNKNOWN`. `judgement_heavy` markings are shown in the table; a `judgement_heavy` criterion that would `FAIL` is coerced to `UNKNOWN` before propagation.

| Rule | Scheme / effect | Encoded criterion | Missing / judgement handling |
| --- | --- | --- | --- |
| **R01** | PMEGP · eligibility | `age > 18` (years) | Missing age → `UNKNOWN` |
| **R02** | PMEGP · eligibility | `not (project_type == "expansion" or project_type == "upgrade")` — new project only | Missing/unclear `project_type` → `UNKNOWN` |
| **R03** | PMEGP · eligibility | `when ((sector == "manufacturing" AND project_cost_inr > 1,000,000) OR (sector == "service" AND project_cost_inr > 500,000)) then education_level >= class_8` | Missing sector/cost/education → `UNKNOWN`; when the condition is `FAIL` the rule is not applicable → `PASS`; education is only consulted when the condition is `PASS` |
| **R04** | PMEGP · eligibility | `all(when sector == "manufacturing" then project_cost_inr <= 5,000,000; when sector in ["service","trading"] then project_cost_inr <= 2,000,000)` | Missing sector/cost → `UNKNOWN`; caps are inclusive |
| **R05** | PMEGP · **informational** | Single criterion `applicant_category in ["general","woman","sc_st"]`; display map: general → `"15% urban / 25% rural"`; woman → `"25% urban / 35% rural"`; sc_st → `"25% urban / 35% rural"` | Missing category → `UNKNOWN` + no display text; **excluded from eligibility aggregation**; never changes outcome. Urban/rural is not a canonical fact in v0.1, so both rates are displayed |
| **R06** | PMEGP · eligibility | `all(family_availed_pmegp == false, udyam_registered == true, activity_on_negative_list == false, pmegp_judgement_clear == true, defaulted_to_bank == false)` | `family_availed_pmegp` and `udyam_registered` are objective (`judgement_heavy=false`); `activity_on_negative_list`, `pmegp_judgement_clear`, and `defaulted_to_bank` are `judgement_heavy=true`, so a failing value becomes `UNKNOWN` (never the sole automatic FAIL); missing field → `UNKNOWN` |
| **R07** | SUI · eligibility | `all(age > 18, first_time_venture == true)` | Missing field → `UNKNOWN` |
| **R08** | SUI · eligibility | `any(all(entity_type == "individual", any(applicant_category == "woman", applicant_category == "sc_st")), all(entity_type == "non_individual", qualifying_promoter_control_pct >= 51))` | Missing values → `UNKNOWN`; individual general category fails; 51% is inclusive; 50.99% fails |
| **R09** | SUI · eligibility | `all(defaulted_to_bank == false, loan_amount_inr >= 1,000,000, loan_amount_inr <= 10,000,000, own_contribution_pct >= 10)` | Missing fields → `UNKNOWN`; loan range is inclusive; `defaulted_to_bank` is objective here (`judgement_heavy=false`) |

Notes:

- **R06 vs R09:** `defaulted_to_bank` is `judgement_heavy=true` in R06 (where source wording requires manual review of default/judgement ambiguity) but `judgement_heavy=false` in R09; thus a `true` value produces `UNKNOWN` under R06 and a hard `FAIL` under R09.
- **R05 display** is data on the informational envelope (`display` mapping), not an extra node type. An unknown enum token in display would yield `FAIL` with no informational text; v0.1 validated facts only contain allowed enum tokens.
- **No SUI margin rule:** the plan mentions a separate “margin 15%” for SUI, but there is no canonical fact for it in v0.1. It was deliberately **not invented or merged** into R09. This remains an **open verification item** before any field/rule is added (see below).

## Rule DSL

### Envelope and node shapes

```jsonc
{
  "id": "R03",                          // ^R0[1-9]$
  "version": "2026.12.1",               // ^YYYY.MM.N$
  "scheme": "PMEGP",                    // PMEGP | SUI | SISFS
  "effect": "eligibility",              // eligibility | informational
  "status": "active",                   // active | inactive (only active evaluates)
  "effective_from": "2026-12-23",
  "valid_to": null,
  "policy_refs": [                      // at least 1, verified verbatim
    {
      "doc_id": "pmegp-guidelines-2023-12-07",
      "doc_version": "sha256:8ceffae0...",
      "page": 1,
      "paragraph": "exact page text[start:end]",
      "start_char": 711,
      "end_char": 914,
      "quote_hash": "sha256:24bacac1..."
    }
  ],
  "root": { "type": "when", "if": { }, "then": { } }
}
```

Allowed nodes (discriminated by `type`):

- `Criterion`: `{type:"criterion", field, op, value, value_type, unit?, enum?, required?, judgement_heavy?, effect}` — `field` must be one of the 16 canonical fact fields, and `value_type`/`unit`/`enum` must match the field spec.
- `all`: `{type:"all", children:[Node, ...]}` (at least 1 child) — strong-Kleene AND.
- `any`: `{type:"any", children:[Node, ...]}` (at least 1 child) — strong-Kleene OR.
- `not`: `{type:"not", child: Node}` — swaps `PASS`/`FAIL`, preserves `UNKNOWN`.
- `when`: `{type:"when", "if": Node, then: Node}` — not-applicable semantics (below).

Closed set of operators: `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `gte_rank`, `lte_rank`. Ordering operators (`gt/gte/lt/lte`) require integer/decimal fields; `in/not_in` require an enum with a value list; `gte_rank/lte_rank` require a ranked enum (`education_level` has `none < class_8 < class_10 < class_12 < graduate`); `eq/ne` apply to enum/boolean/integer/decimal/date/string.

Validation rejects unknown keys, unknown operators/node types/fields/versions, value-type/unit/enum mismatches, invalid ranges/decimal precision, bad policy refs (offsets, page, hash format), `display` on eligibility envelopes, and missing display coverage on informational envelopes. `verify_rule_set` enforces the exact 9 rule IDs, scheme/effect mapping, common non-empty version, at least one `policy_ref` per rule, R05 display, and SISFS closed with no rules. `app/rules` has an import guard (stdlib, `pydantic`, and `app.domain.*` only).

### Strong-Kleene semantics

Values are `PASS` (true), `FAIL` (false), `UNKNOWN`.

| A | B | `A AND B` | `A OR B` |
| --- | --- | --- | --- |
| PASS | PASS | PASS | PASS |
| PASS | FAIL | FAIL | PASS |
| PASS | UNKNOWN | UNKNOWN | PASS |
| FAIL | FAIL | FAIL | FAIL |
| FAIL | UNKNOWN | FAIL | UNKNOWN |
| UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |

- `NOT`: `PASS ↔ FAIL`; `UNKNOWN → UNKNOWN`.
- `WHEN(condition, then)`: condition `FAIL` → `PASS` (rule not applicable); condition `PASS` → evaluate `then`; condition `UNKNOWN` → `UNKNOWN` (do not evaluate `then`).
- Criterion with absent required fact → `UNKNOWN` and add field to `missing_paths`; absent non-required fact → `PASS` (not missing); present value that fails type/range validation → `UNKNOWN` + missing path; otherwise compare per operator. A failing criterion with `judgement_heavy=true` is coerced to `UNKNOWN` **before** propagation, so judgement can never be the sole automatic `FAIL`.
- Informational envelope: root must be a single enum criterion; present value with a display entry → `PASS` and `informational=display[value]`; value not in display → `FAIL` and `informational=null`; missing/invalid → `UNKNOWN`, `informational=null`, field in `missing_paths`. Informational results are reported alongside rules but excluded from the outcome calculation.

### Outcome aggregation

Eligibility rules of the profile's scheme are combined as a conjunction:

- any eligibility `FAIL` → **`ineligible`** (even if another rule is `UNKNOWN`);
- else any eligibility `UNKNOWN` → **`needs_review`**;
- else **`eligible`**.

Zero accepted facts makes all required criteria `UNKNOWN`, yielding `needs_review` — never a terminal outcome. `informational` rules and their missing fields do not affect the outcome. Rules are evaluated in `rule_id` order.

## Policy citations, source TTL, and verification

Every rule cites at least one exact span in an approved stored document version. Rule `policy_refs` bind `doc_id`, `doc_version` (demo file `sha256:<hex>`), `page`, `start_char`, `end_char`, `paragraph`, and `quote_hash` (`sha256:` of the exact paragraph). At preview/decision and before extraction:

- the rule must be inside `[effective_from, valid_to]` for the evaluation as-of date;
- the referenced document version must exist with the matching `doc_id`/`doc_version` and a `verified_at` not after the as-of;
- `verify_policy_ref` checks exact page/offset text equality, quote hash, and the **90-day source TTL** (`POLYDAE_SOURCE_TTL_DAYS=90`; `(as_of - verified_at).days <= 90`);
- failures surface as `422 stale_source` on decisions/extraction (or `stale=true` in preview); closed/archived schemes (SISFS) are read-only in the UI and return `409 scheme_closed` on API decision, extraction, and manual-fact/accept/reject writes (reads remain available).

The UI badge on a rule citation is exactly **“policy quote matched verbatim; threshold manually reviewed”**. It asserts citation integrity plus manual threshold review against the stored curated demo excerpt — it does **not** assert that an applicant fact is verified, nor that the threshold is legally correct.

### Current citation bindings

All 9 rule refs are verified against the curated synthetic demo excerpts by `scripts/check_sources.py` (offline; no network):

| Rule | doc_id | page | start–end | quote_hash |
| --- | --- | --- | --- | --- |
| R01 | `pmegp-guidelines-2023-12-07` | 1 | 470–540 | `sha256:f08b4a2ceab3b0e423ab08fe4fb5cf70dfe3517e3c50875b9922e4779ded2d5c` |
| R02 | `pmegp-guidelines-2023-12-07` | 1 | 562–684 | `sha256:2375dac9bb819f72499f4e8d574631492eb632b3750ab84af278a6a7ad62a5a9` |
| R03 | `pmegp-guidelines-2023-12-07` | 1 | 711–914 | `sha256:24bacac15ba0aea4f23c283b5853cb06c2a9777107185ffc7629b793bc6d8f5d` |
| R04 | `pmegp-guidelines-2023-12-07` | 1 | 940–1063 | `sha256:610f3335c5fb1801a536d0205193475e09174ed987258eda5ef927751e5049c5` |
| R05 | `pmegp-guidelines-2023-12-07` | 1 | 1095–1278 | `sha256:529804b2d2ea00057365aebac170e51ad66647727f2e8910ccb6faf5854d58e7` |
| R06 | `pmegp-guidelines-2023-12-07` | 1 | 1327–1649 | `sha256:82ed3f507746a8ca2ab0d56039b9b17c744e9eaa119256a2cbe8edf078f144a4` |
| R07 | `stand-up-india-guidelines` | 1 | 440–543 | `sha256:b37d3822739af85928328f294ffd52f98881666407e2da96c29983d30cce53c4` |
| R08 | `stand-up-india-guidelines` | 1 | 589–755 | `sha256:a8291073d5b97911a9b693439df3eafb331526812125647f906afdac23e30b87` |
| R09 | `stand-up-india-guidelines` | 1 | 801–987 | `sha256:1d006722c3a012cfd029c5c90aac5f2fb0479d399a75b0f7526dfcffba355f2d` |

Document version bindings: `pmegp-guidelines-2023-12-07` → `sha256:8ceffae0fde65169a560f8eca94838bc9e5ab926f02e636a138265230f4cfebc`; `stand-up-india-guidelines` → `sha256:eea3c0048de698a94d3767e6ddaa9c3af74c8c81f667e359e53dfc8132966177`. Full source URLs, licenses, and provenance are in [`docs/SOURCES.md`](SOURCES.md).

## Sources, TTL, and open verification items

- **Sources:** `sources/demo/pmegp.txt` and `sources/demo/stand-up-india.txt` are **curated synthetic demo excerpts** created for offline testing, not official PDFs and not a redistributed corpus. Official URLs and license metadata live in `sources/manifest.json` and `docs/SOURCES.md`; both are recorded for curator verification only. Rules are bound to the demo excerpts by hashes and exact offsets.
- **TTL / staleness:** both demo documents have `verified_at = 2026-12-23`. With the 90-day TTL, evaluation as-of dates after 2027-03-23 (for example the synthetic `2027-06-01` staleness fixture) fail with `stale_source`. Rule `effective_from = 2026-12-23`, `valid_to = null`.
- **Open item — SUI margin 15%:** the plan describes a separate “margin 15%” condition for SUI, but v0.1 has no canonical fact for margin. It is not encoded in R09 and no field was invented. Before claiming coverage, confirm the official wording and add a versioned rule/field + verified citation, or explicitly document it as out of scope.
- **Open item — official wording confirmation:** before publishing beyond this prototype, re-verify exact official wording for the special-category definitions (R05 display), negative-list/default/judgement wording (R06), and SUI margin (R09). If unambiguous official source text is unavailable, mark the relevant criterion `judgement_heavy` (→ `UNKNOWN`) rather than inventing a threshold. The current demo excerpts encode the plan’s curated scope and must not be presented as legal policy text.
- **Demo excerpt provenance:** the two committed excerpts are synthetic and short; the evaluation reports retrieval recall@5 = 1.0 with the explicit caveat that it is trivially 1.0 because each excerpt fits one chunk/page and is not a discriminative retrieval benchmark.

Related docs: [`docs/SOURCES.md`](SOURCES.md), [`docs/EVAL.md`](EVAL.md), [`docs/ARCHITECTURE.md`](ARCHITECTURE.md).
