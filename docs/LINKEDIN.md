# LinkedIn post draft — polyDae

Post draft with demo media available in [`docs/`](DEMO.md): [`demo.gif`](demo.gif), [`demo.mp4`](demo.mp4), and [`screenshots/`](screenshots/). Replace `[REPO_URL]` with the repository link before posting. Keep the disclaimer and limitations intact.

---

**Draft**

I built **polyDae**, a local-first eligibility copilot for two live MSME/startup schemes (PMEGP and Stand-Up India), with an archived read-only SISFS view.

The problem I wanted to probe: eligibility decisions mix sensitive applicant data with policy rules that change. A hosted chatbot that blends the two is hard to audit. So I split them: curated, versioned policy excerpts and manually authored JSON rules make the decision; a small local LLM only helps normalize an applicant note into proposed facts, which a human reviews one by one. HTTP runs on loopback for a single trusted local user — no hosted LLM API, no telemetry.

What is in the prototype:

- **Versioned boolean rule DSL with strong-Kleene evaluation.** Nine authored rules (eight eligibility + one informational) encode PMEGP and SUI thresholds, with `PASS`/`FAIL`/`UNKNOWN` propagation, judgement-heavy `FAIL → UNKNOWN` abstention, closed-scheme gating, and a 90-day source TTL. Citations explain thresholds on the rule, never on the applicant fact.
- **Local normalization with per-fact human review and an audit trail.** Ollama `qwen2.5:1.5b` proposes schema-validated facts with `llm` provenance (no citations, no auto-accept); every fact is accepted, edited, or rejected individually via ETags. Decisions, overrides, and audit events are immutable at the SQLite trigger level, with a hash chain binding the decision payload to its audit event.
- **Layered evaluation and honest boundary conditions.** E1 checks rule/gold fixture consistency; E2 compares regex and live local-LLM normalization; E3 reports oracle-accepted and auto-accept decision outcomes with Wilson CIs. The committed report is n=30 synthetic inputs, single disclosed annotator, run with live Ollama 0.40.25 + `qwen2.5:1.5b` (GPU). On this small set the regex baseline was stronger: E2 287/287 fields exact and 30/30 schema-valid vs LLM 231/287 (80.5%) and 22/30 (73.3%); auto-accept regex had 1/30 terminal error [95% Wilson CI 0.0059–0.1667] vs LLM 3/30 (10.0%, CI 0.0346–0.2562).

**One honest limitation:** this is a working prototype, not an official determination tool or legal advice. It assumes a **single trusted local user** with no accounts, authentication, or RBAC; loopback binding plus Host/Origin/CSRF checks are defense-in-depth against browser/cross-origin requests, not multi-user isolation, and the local host/filesystem/DB/Ollama are trusted. The policy text is clearly labelled curated synthetic demo material, not official documents; policy citations prove verbatim location and hash match plus manual threshold review, not legal correctness. The evaluation is small and directional (n=30, single annotator, one quantized 1.5B model; the live LLM baseline was weaker than regex and had 3/30 terminal errors), and the audit chain “detects local row edits unless the chain is recomputed; no external anchor; not tamper-proof against local root.” Deleting a profile tombstones the label and removes notes/facts/jobs/queue item, but decisions/overrides retain hashes (including guessable low-entropy value hashes) and override reasons; it is not DPDP compliant, and auth/OCR/state variations are out of scope for v0.1.

Design themes: structured extraction, explainable/responsible AI, and neurosymbolic propose-then-decide applied to a real policy workflow. Next step if it were deployed: instrument override rate, escalation rate, and policy-drift via version/as-of snapshots.

Repo: [REPO_URL]

*Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying.*

---

## Suggested attachments, captions & alt text

- Attach [`docs/demo.gif`](demo.gif) (12s loop), [`docs/demo.mp4`](demo.mp4) (2:18.9, captions in [`docs/demo.srt`](demo.srt)), or the 25s `/brag` launch film [`brag-output/brag.mp4`](../brag-output/brag.mp4) (poster [`brag-output/brag.jpg`](../brag-output/brag.jpg)), plus one or more route screenshots from [`docs/screenshots/`](screenshots/).
- Suggested GIF/video caption: “polyDae demo — synthetic case note → local LLM fact proposals with per-fact human acceptance → deterministic rule trace with verified policy citation → decision and audit view. Synthetic demo data only.”
- Alt text for the GIF/video/screenshots must include: “Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying.”
- More captions, timestamps, and capture notes: [`docs/DEMO.md`](DEMO.md).

## Posting checklist

- [ ] Replace `[REPO_URL]` with the final repository URL.
- [ ] Keep the “curated synthetic demo excerpts” wording and the honest live-LLM numbers/limitations; do not claim official policy coverage, zero terminal errors, injection-proof security, or tamper-proof audit.
- [ ] Attach only media from `docs/` that matches the committed prototype, and include the exact disclaimer in captions/alt text (see suggested text above).
- [ ] Re-check `eval/report.md` before posting if you re-ran `make eval`; if numbers change, update the README table and `scripts/check_report.py` must pass.
