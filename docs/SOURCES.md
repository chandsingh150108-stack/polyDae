# Sources and provenance — polyDae v0.1

polyDae does **not** redistribute an official policy corpus. The repository ships two short, clearly labelled **curated synthetic demo excerpts** for offline seed/evaluation and records official source URLs for curator verification. Rules bind to the local demo excerpts by SHA-256, page, character offsets, verbatim paragraph, and quote hash. This file records the official URLs, licenses/terms notes, demo excerpt hashes, and provenance caveats.

> **Status:** policy scope/as-of is **2026-12-23** (from `plan.md`). Official URLs below were transcribed from `plan.md` §4 and `sources/manifest.json`; they were **not fetched or re-verified during this documentation pass**. Re-verify source content, status, dates, and license terms with the official authority before publishing or relying on any threshold. Nothing here is legal advice.

## Official source references

| Reference | Official URL | Used for / status in v0.1 | License / terms note |
| --- | --- | --- | --- |
| PMEGP Revised Guidelines (07 Dec 2023) | https://pmegp.msme.gov.in/Documents/UserManual/Revisedguidelines07.12.2023.pdf | PMEGP scheme source; `sources/manifest.json` `source_id: pmegp-guidelines-2023-12-07`; `schemes/pmegp.json` `effective_from: 2023-12-07`; rule citations R01–R06 bind to the curated demo excerpt | Government of India official scheme guidelines; not redistributed — curated demo excerpt only; verify with the official authority |
| Stand-Up India — Scheme Guidelines | https://standupmitra.in/Home/SchemeGuidelines | SUI guidelines reference; `sources/manifest.json` `source_id: stand-up-india-guidelines`; rule citations R07–R09 bind to the curated demo excerpt | Government of India official scheme guidelines; not redistributed — curated demo excerpt only; verify with the official authority |
| Stand-Up India — Features / Schemes page | https://standupmitra.in/Home/SUISchemes | SUI scheme metadata `source_urls` in `schemes/stand-up-india.json`; recorded reference, not cited by rule spans | Government of India official scheme page; reference only; not redistributed |
| PIB continuation release (11 Nov 2026) | https://pib.gov.in/PressReleasePage.aspx?PRID=2334979 | Planned official reference for scheme continuation context; **not** cited by v0.1 rules and not present in `sources/manifest.json` | Government of India press release; reference only; not redistributed |
| SISFS Guidelines | https://startupindia.gov.in/content/dam/invest-india/Templates/public/Guidelines%20for%20Startup%20India%20Seed%20Fund%20Scheme.pdf | Archived SISFS scheme metadata `source_urls`; SISFS is `closed` (`valid_to: 2026-05-31`) with **zero rules** and no decisions; reference only | Government of India official scheme guidelines; not redistributed; reference only |
| Startup Schemes Playbook (June 2026) | https://www.startupindia.gov.in/content/dam/startupindia/homebanners/Startup-Schemes-Playbook-June-2026.pdf | Planned reference; **not** cited by v0.1 rules and not present in `sources/manifest.json` | Government of India publication; reference only; not redistributed |
| DPIIT Recognition page | https://www.startupindia.gov.in/content/sih/en/startupgov/startup_recognition_page.html | **v0.2 / out of scope** for v0.1; recorded in plan as a later source; **not** in current `sources/manifest.json` and no v0.1 rules | Government of India page; reference only; not redistributed |
| Startup India Gazette (06 Feb 2026) | https://www.startupindia.gov.in/content/dam/invest-india/Templates/public/Gazette_060226.pdf | Reference only; not cited by v0.1 rules and not in `sources/manifest.json` | Government of India publication; reference only; not redistributed |

**External runtime components:** host **Ollama** (MIT License) and the default model **`qwen2.5:1.5b`** (Apache License 2.0) are external prerequisites and are not redistributed in this repository. The Docker base image `python:3.11-slim` digest is pinned in the Dockerfile; third-party Python package licenses are summarized in [`THIRD_PARTY_NOTICES`](../THIRD_PARTY_NOTICES). Project code/docs are GPL-2.0-or-later ([`LICENSE`](../LICENSE)).

## Curated synthetic demo excerpts (committed, offline)

The only policy text stored in the repository is the two short curated synthetic excerpts below. They are **not official documents**, not extracts copied from the official PDFs, and not a substitute for the official scheme guidelines; they were authored to exercise the ingestion/citation/evaluation pipeline offline. Each file starts with `#` attribution headers naming the title, source URL, license note, and a “curated synthetic demo excerpt” disclaimer; citable spans begin after the header block.

Manifest: `sources/manifest.json` (SHA-256 `28dc281cb1b6b5e4897eb33d767075a4ad5106886978edd790e71dfb00cc9149`, `as_of: 2026-12-23`).

| `source_id` | Scheme | Demo file | Bytes | Demo file SHA-256 (= `doc_version` without `sha256:` prefix) | `verified_at` / as-of |
| --- | --- | --- | ---: | --- | --- |
| `pmegp-guidelines-2023-12-07` | PMEGP | `sources/demo/pmegp.txt` | 1652 | `8ceffae0fde65169a560f8eca94838bc9e5ab926f02e636a138265230f4cfebc` | 2026-12-23 |
| `stand-up-india-guidelines` | SUI | `sources/demo/stand-up-india.txt` | 990 | `eea3c0048de698a94d3767e6ddaa9c3af74c8c81f667e359e53dfc8132966177` | 2026-12-23 |

Manifest titles/licenses:

- `pmegp-guidelines-2023-12-07` — title: “PMEGP Revised Guidelines (curated synthetic demo excerpt)”; license field: “Government of India official scheme guidelines; not redistributed — curated demo excerpt only; verify with the official authority”; notes: curated synthetic demo excerpt derived from the approved plan scope; not an official document and not legal advice.
- `stand-up-india-guidelines` — title: “Stand-Up India Guidelines (curated synthetic demo excerpt)”; license field: “Government of India official scheme guidelines; not redistributed — curated demo excerpt only; verify with the official authority”; notes: curated synthetic demo excerpt derived from the approved plan scope; not an official document and not legal advice; related official features URL recorded.

### Rule citation spans

Each rule has exactly one `policy_ref` pointing into one of the demo excerpts (page 1). `scripts/check_sources.py` verifies page text offsets, exact paragraph equality, quote hashes, manifest demo hashes, scheme/doc mapping, and rule/scheme validation offline.

| Rule | Demo `doc_id` | `doc_version` | Page | Start–end | `quote_hash` |
| --- | --- | --- | ---: | --- | --- |
| R01 | `pmegp-guidelines-2023-12-07` | `sha256:8ceffae0...4cfebc` | 1 | 470–540 | `sha256:f08b4a2ceab3b0e423ab08fe4fb5cf70dfe3517e3c50875b9922e4779ded2d5c` |
| R02 | `pmegp-guidelines-2023-12-07` | `sha256:8ceffae0...4cfebc` | 1 | 562–684 | `sha256:2375dac9bb819f72499f4e8d574631492eb632b3750ab84af278a6a7ad62a5a9` |
| R03 | `pmegp-guidelines-2023-12-07` | `sha256:8ceffae0...4cfebc` | 1 | 711–914 | `sha256:24bacac15ba0aea4f23c283b5853cb06c2a9777107185ffc7629b793bc6d8f5d` |
| R04 | `pmegp-guidelines-2023-12-07` | `sha256:8ceffae0...4cfebc` | 1 | 940–1063 | `sha256:610f3335c5fb1801a536d0205193475e09174ed987258eda5ef927751e5049c5` |
| R05 | `pmegp-guidelines-2023-12-07` | `sha256:8ceffae0...4cfebc` | 1 | 1095–1278 | `sha256:529804b2d2ea00057365aebac170e51ad66647727f2e8910ccb6faf5854d58e7` |
| R06 | `pmegp-guidelines-2023-12-07` | `sha256:8ceffae0...4cfebc` | 1 | 1327–1649 | `sha256:82ed3f507746a8ca2ab0d56039b9b17c744e9eaa119256a2cbe8edf078f144a4` |
| R07 | `stand-up-india-guidelines` | `sha256:eea3c004...2966177` | 1 | 440–543 | `sha256:b37d3822739af85928328f294ffd52f98881666407e2da96c29983d30cce53c4` |
| R08 | `stand-up-india-guidelines` | `sha256:eea3c004...2966177` | 1 | 589–755 | `sha256:a8291073d5b97911a9b693439df3eafb331526812125647f906afdac23e30b87` |
| R09 | `stand-up-india-guidelines` | `sha256:eea3c004...2966177` | 1 | 801–987 | `sha256:1d006722c3a012cfd029c5c90aac5f2fb0479d399a75b0f7526dfcffba355f2d` |

Full doc versions: `pmegp-guidelines-2023-12-07` = `sha256:8ceffae0fde65169a560f8eca94838bc9e5ab926f02e636a138265230f4cfebc`; `stand-up-india-guidelines` = `sha256:eea3c0048de698a94d3767e6ddaa9c3af74c8c81f667e359e53dfc8132966177`. Gold locators in `eval/gold/gold.json` match these values and store no quotes.

## Fetching and verification workflow

- `scripts/check_sources.py` — **offline** verifier (no network): checks manifest structure, HTTPS source URLs, demo files/hashes/headers, 1:1 `source_id` ↔ rule `doc_id`, rule/scheme validation, and every rule `policy_ref` page/offset/paragraph/hash. Run: `uv run --no-sync python scripts/check_sources.py`. In this repo snapshot it reports `{"ok": true, "policy_refs": 9, "rules": 9, "schemes": 3, "sources": 2}`.
- `scripts/fetch_sources.py` — **optional curator-only network download** (never imported by app runtime): reads `sources/manifest.json`, GETs only manifest URLs with a User-Agent and 20 MiB/30 s limits, writes `sources/official/<source_id>.bin` (`0600`) and `sources/official/FETCH_LOCK.json` (URL, HTTP status, SHA-256, bytes, retrieved_at); `sources/official/` is gitignored and never committed. It does not modify demo excerpts, rules, or `data/`. `make fetch-sources` invokes it from the local `.venv` (requires network).
- App runtime never fetches `source_url`; it validates URL metadata (`http`/`https` on upload; `https` in manifest) and stores it as metadata only.

## Re-verification checklist before publishing

1. Fetch/verify the official documents and confirm current status, thresholds, special-category definitions, negative-list/default wording, and SUI margin/open item.
2. Replace or expand curated demo excerpts only with reviewed material and matching license/redistribution decisions; update hashes, offsets, rule `policy_refs`, gold locators, and re-run `check_sources.py`, `make eval`, and `check_report.py`.
3. Preserve the provenance note that the current excerpts are synthetic and not official policy text; do not present them as legal advice or an official determination.
4. Record retrieved dates/hashes for any fetched official corpus and keep it out of git unless redistribution terms allow it.

Related docs: [`docs/RULES.md`](RULES.md), [`docs/EVAL.md`](EVAL.md), [`docs/BUILD_LOCK.md`](BUILD_LOCK.md), [`README.md`](../README.md).
