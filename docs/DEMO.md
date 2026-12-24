# Demo media, storyboard, and captions

Snapshot date: **2026-12-24**. All assets were captured from the committed polyDae UI after the
2026-12-23 Ollama/Docker verification, using **synthetic demo data only**. No real personal data
is used.

> **Disclaimer (v2026-12-23):** Decision support only — not legal, financial, or official
> eligibility advice, and not a government determination. Scheme rules change; verify with the
> official authority before applying.

## 25-second `/brag` launch film

The repo also includes a **25-second, 1920×1080 silent-with-music launch film** generated with the
downloaded [`/brag` skill](https://github.com/latent-spaces/brag) and rendered locally with
HyperFrames:

- [`brag-output/brag.mp4`](../brag-output/brag.mp4) — final video (poster baked as frame 0)
- [`brag-output/brag.jpg`](../brag-output/brag.jpg) — poster / social thumbnail
- [`brag-output/share-copy.txt`](../brag-output/share-copy.txt) — caption
- [`brag-output/brag-plan.md`](../brag-output/brag-plan.md) — plan & storyboard
- [`brag-output/composition-brief.md`](../brag-output/composition-brief.md) — HyperFrames brief
- [`brag-output/composition/`](../brag-output/composition/) — editable HyperFrames source
- [`brag-output/CREDITS.md`](../brag-output/CREDITS.md) — music/SFX/font/GSAP credits

It uses real UI screenshots (`fact-card-llm`, `rule-citation`, `audit-crop`) on warm paper with
Newsreader/Inter/JetBrains Mono; music is Sascha Ende “Happy Beats / Business Moves” Vol. 12
(CC BY 4.0), SFX are Kenney (CC0), and the exact disclaimer appears in the closing notice bar.

## Assets

| Asset | File | Details |
| --- | --- | --- |
| 12-second GIF | [`docs/demo.gif`](demo.gif) | 960×540, 10 fps, 12.0 s, 6.1 MiB; silent loop |
| Demo video | [`docs/demo.mp4`](demo.mp4) | 1280×720, 30 fps H.264 + AAC stereo + embedded English subtitles (`mov_text`), **2:18.9** (138.933 s), ~11 MiB |
| Captions / transcript | [`docs/demo.srt`](demo.srt) | 27 cues; includes the exact disclaimer as cue 27 (00:02:03–00:02:18) |
| Review queue screenshot | [`docs/screenshots/01-review-queue.png`](screenshots/01-review-queue.png) | 1600×1149; `/review-queue` |
| Case workspace screenshot | [`docs/screenshots/02-case-workspace.png`](screenshots/02-case-workspace.png) | 1600×1100; `/cases/prof_000000000001` |
| Decision & audit screenshot | [`docs/screenshots/03-decision-audit.png`](screenshots/03-decision-audit.png) | 1600×1100; `/decisions/dec_44fd47cb05c8` |

The video is narrated with a synthetic voice (Edge TTS, `en-IN-NeerjaNeural`) generated at
authoring time. That is a docs production step only — the app runtime has no TTS dependency and
no outbound network. The normalization screen recording uses **live local Ollama 0.40.25 +
`qwen2.5:1.5b`** on a temporary seeded data directory; the UI is the committed source tree.

### Screenshot captions / alt text

Use these when attaching screenshots to a post:

- **Review queue:** “polyDae review queue with synthetic cases SYN-CASE-01/02/03, status filters,
  and the new synthetic case form. Synthetic demo data only. Decision support only — not legal,
  financial, or official eligibility advice, and not a government determination. Scheme rules
  change; verify with the official authority before applying.”
- **Case workspace:** “polyDae case workspace for synthetic case SYN-CASE-01: applicant note,
  per-fact acceptance, manual fact form, decision preview, and policy-cited rule trace. Synthetic
  demo data only. Decision support only — not legal, financial, or official eligibility advice,
  and not a government determination. Scheme rules change; verify with the official authority
  before applying.”
- **Decision & audit:** “polyDae decision record and rule trace with policy citations, input fact
  hashes, and the audit hash chain limitation notice. Synthetic demo data only. Decision support
  only — not legal, financial, or official eligibility advice, and not a government
  determination. Scheme rules change; verify with the official authority before applying.”

## 12-second GIF shot list

Captured from synthetic case `SYN-DEMO-26` (PMEGP, UP, as-of 2026-12-23) plus seeded decision
`SYN-CASE-03`:

| Time | Visual | On-screen caption |
| --- | --- | --- |
| 0–3.2 s | Case metadata + applicant note; pointer over **Normalize note** | `1 · Case & applicant note → Normalize note` |
| 3.2–6.4 s | Facts list with `llm` provenance badge; **Accept as proposed** on one fact | `2 · Local LLM proposes facts → human accepts each fact` |
| 6.4–9.4 s | Decision rule trace with policy quote and exact “policy quote matched verbatim; threshold manually reviewed” badge | `3 · Rule trace + verified policy citation` |
| 9.4–12 s | Decision page scrolled to override/audit area with verified hash chain and limitation notice | `4 · Decision & audit · github.com/chandsingh150108-stack/polyDae` |

**Suggested GIF caption/alt text (exact disclaimer included):**
“12-second polyDae demo: a synthetic case note, local Ollama proposals with per-fact human
acceptance, a deterministic rule trace with a verified policy citation, and the append-only
audit view. Synthetic demo data only. Decision support only — not legal, financial, or official
eligibility advice, and not a government determination. Scheme rules change; verify with the
official authority before applying.”

## Video storyboard (2:18.9)

Voiceover is burned into the audio track; the same text is in [`docs/demo.srt`](demo.srt) and
embedded as a soft subtitle track.

| Approx. time | Section | What is shown |
| --- | --- | --- |
| 0:00–0:11 | Hook | Title card; review queue → open `SYN-CASE-01` |
| 0:11–0:30 | Policy, rules, citations | Policy/rules/citation slide; decision page rule trace with R01/R02 quotes and policy badge |
| 0:31–0:57 | Normalization + per-fact review | Live local Ollama normalization of synthetic note `SYN-DEMO-26`: pending job → proposed facts with `llm` provenance → accept `age`, reject irrelevant `loan_amount_inr` with reason; decision preview stays `needs_review` |
| 0:58–1:18 | Needs review, overrides, audit | `SYN-DEMO-NR` with `needs_review` + missing required fields; decision page overrides forms, override history, audit hash chain badge, and audit-limitation notice |
| 1:18–1:48 | Evaluation + honest failure | E1/E2/E3 metrics slide (live Ollama numbers, Wilson CI); “A wrong accepted fact can flip an outcome” slide with 3/30 terminal errors and 4 injection-fixture note |
| 1:49–2:18 | Run locally, roadmap, disclaimer | Quickstart slide (`docker compose up --no-build`, 305 tests, repo URL, v0.2 roadmap); closing slide with **exact disclaimer** and prototype limits |

**What the video says (accuracy notes):**

- Default model: local Ollama `qwen2.5:1.5b` (Apache-2.0), temperature 0, JSON-schema-constrained,
  strict validation, at most one repair; no hosted LLM API or runtime outbound network.
- 9 authored rules: 8 eligibility + 1 informational; PMEGP and Stand-Up India live; SISFS archived
  and read-only; strong-Kleene `PASS` / `FAIL` / `UNKNOWN`.
- Normalization is smoke-tested against **4 injection fixtures**, not “injection-proof”.
- Live eval numbers match `eval/report.json`: E2 LLM 231/287 fields (80.5%), 22/30 schema-valid
  (73.3%); E3 auto-accept LLM 19/30 exact (63.3%), 3/30 terminal errors (10.0%, Wilson 95% CI
  [0.0346, 0.2562]); regex baseline stronger on this synthetic set; n=30 directional only.
- Audit limitation stated verbatim: “detects local row edits unless the chain is recomputed; no
  external anchor; not tamper-proof against local root.”
- Policy text is curated synthetic demo material, not official documents; citations prove
  verbatim location/hash match plus manual threshold review, not legal correctness.
- Not an official determination tool; single trusted local user; no auth/RBAC; not DPDP
  compliant; profile deletion is not full erasure; DPIIT Recognition is v0.2 work.

## Re-recording notes

The media files are manual documentation artifacts, not generated by tests or the app runtime.
To re-record after UI changes:

1. Seed a temporary data directory (keeps the working `./data` untouched) and start the app on
   loopback:
   `POLYDAE_DATA_DIR=/tmp/polydae-demo POLYDAE_DB_PATH=/tmp/polydae-demo/polydae.sqlite3 make seed`
   then serve with Compose/local uvicorn on `127.0.0.1`.
2. Start host Ollama with `qwen2.5:1.5b` available; use each form’s normal CSRF token and run
   the explicit worker `app.services.jobs.run_job(job_id)` after enqueueing extraction (v0.1
   does not auto-schedule jobs).
3. Capture screenshots with Playwright/Chromium at 1600 px width; record clips at 1280×720 and
   assemble with `ffmpeg` (H.264 yuv420p + AAC + `mov_text`; GIF via palettegen/paletteuse).
4. Update this file and `README.md` if screenshots, wording, or numbers change; run
   `scripts/check_report.py`, `scripts/check_sources.py`, and `scripts/check_secrets.py`.
5. Keep the exact disclaimer and “curated synthetic demo excerpts” wording intact.
