# LinkedIn post draft — polyDae

Text-only draft (no GIF/image required). Replace `[REPO_URL]` with the repository link before posting. Keep the disclaimer and limitations intact.

---

**Draft**

I built **polyDae**, a local-first eligibility copilot for two live MSME/startup schemes (PMEGP and Stand-Up India), with an archived read-only SISFS view.

The problem I wanted to probe: eligibility decisions mix sensitive applicant data with policy rules that change. A hosted chatbot that blends the two is hard to audit. So I split them: curated, versioned policy excerpts and manually authored JSON rules make the decision; a small local LLM only helps normalize an applicant note into proposed facts, which a human reviews one by one. HTTP runs on loopback for a single trusted local user — no hosted LLM API, no telemetry.

What is in the prototype:

- **Versioned boolean rule DSL with strong-Kleene evaluation.** Nine authored rules (eight eligibility + one informational) encode PMEGP and SUI thresholds, with `PASS`/`FAIL`/`UNKNOWN` propagation, judgement-heavy `FAIL → UNKNOWN` abstention, closed-scheme gating, and a 90-day source TTL. Citations explain thresholds on the rule, never on the applicant fact.
- **Local normalization with per-fact human review and an audit trail.** Ollama `qwen2.5:1.5b` proposes schema-validated facts with `llm` provenance (no citations, no auto-accept); every fact is accepted, edited, or rejected individually via ETags. Decisions, overrides, and audit events are immutable at the SQLite trigger level, with a hash chain binding the decision payload to its audit event.
- **Layered evaluation and honest boundary conditions.** E1 checks rule/gold fixture consistency; E2 compares regex and optional local-LLM normalization; E3 reports oracle-accepted and auto-accept decision outcomes with Wilson CIs. The committed report is n=30 synthetic inputs, single disclosed annotator, with LLM rows explicitly **skipped/unavailable** (Ollama was unreachable when the report was generated); the auto-accept regex baseline had 1/30 terminal error [95% Wilson CI 0.0059–0.1667].

**One honest limitation:** this is a working prototype, not an official determination tool or legal advice. It assumes a **single trusted local user** with no accounts, authentication, or RBAC; loopback binding plus Host/Origin/CSRF checks are defense-in-depth against browser/cross-origin requests, not multi-user isolation, and the local host/filesystem/DB/Ollama are trusted. The policy text is clearly labelled curated synthetic demo material, not official documents; policy citations prove verbatim location and hash match plus manual threshold review, not legal correctness. The evaluation is small and directional (and its LLM rows are skipped/unavailable because Ollama was unreachable when the committed report was generated), and the audit chain “detects local row edits unless the chain is recomputed; no external anchor; not tamper-proof against local root.” Deleting a profile tombstones the label and removes notes/facts/jobs/queue item, but decisions/overrides retain hashes (including guessable low-entropy value hashes) and override reasons; it is not DPDP compliant, and auth/OCR/state variations are out of scope for v0.1.

Built after WADLA 5.0, applying workshop themes (structured extraction, XAI/responsible AI, neurosymbolic propose-then-decide) to a real policy workflow. Next step if it were deployed: instrument override rate, escalation rate, and policy-drift via version/as-of snapshots.

Repo: [REPO_URL]

*Decision support only — not legal, financial, or official eligibility advice, and not a government determination. Scheme rules change; verify with the official authority before applying.*

---

## Posting checklist

- [ ] Replace `[REPO_URL]` with the final repository URL.
- [ ] Keep the “curated synthetic demo excerpts” and “LLM rows skipped/unavailable” wording; do not claim official policy coverage, zero terminal errors, injection-proof security, or tamper-proof audit.
- [ ] Attach screenshots/video only if they match the committed prototype and include the exact disclaimer in captions/alt text.
- [ ] Re-check `eval/report.md` before posting if you re-ran `make eval` (especially if Ollama was available and LLM rows changed).
