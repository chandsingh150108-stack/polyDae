# Brag Plan: polyDae

## What is this app?

A local-first, auditable eligibility copilot for MSME/startup schemes: curated policy excerpts and
authored JSON rules decide **eligible / ineligible / needs_review**, while a small local LLM only
normalizes an applicant note into proposed facts for per-fact human review.

## The angle

**“The LLM doesn’t get to decide.”** A quiet editorial product film that treats policy and audit
artifacts like a paper dossier — because the whole point of polyDae is that the model is not the
authority. Real UI exhibits (a proposed fact card, a rule/citation card, an audit hash-chain view)
land on warm paper with oversized serif statements and indigo/teal policy marks. Confidence comes
from restraint, not hype.

## Hook (first 2–3 seconds)

Full-bleed warm paper with a drifting ◆ watermark. The headline slams in word by word:
**“The LLM doesn’t get to decide.”** The word **“decide.”** lands in teal italic with a small amber
marker swipe; subline resolves: **“A local-first, auditable eligibility copilot.”**

## Key moments (the middle)

- **01 · A local model proposes facts.** Real case-workspace fact card (`applicant_category`,
  `provenance: llm`, `proposed`, accept/edit/reject forms) slides in and settles on a beat:
  **“Nothing is auto-accepted.”** Three small chips — **accept / edit / reject** — tick in on the
  beat grid, with the real UI note: “No bulk acceptance — review each fact individually.”
- **02 · Rules decide.** Real Rule R01 citation card (`PASS`, verbatim quote, `hash` metadata)
  lands with the indigo badge enlarged as a prominent stamp: **“§ policy quote matched verbatim;
  threshold manually reviewed.”** Supporting copy: “Nine authored JSON rules for PMEGP and
  Stand-Up India. SISFS is archived and read-only.” Small tri-state legend: `PASS / FAIL /
  UNKNOWN`.
- **03 · Decisions and audit.** Real audit-hash-chain view crops in showing **chain verified · 39
  events checked** and the exact limitation box. Copy: **“Immutable decisions. Overrides append.
  Nothing edits the record.”** Honest footnote: “Audit chain detects local edits unless
  recomputed — not tamper-proof against local root.”

## Outro / punchline

Blur-crossfade to paper: ◆ mark + **polyDae**, the line **“LLM proposes. Rules decide.”**, repo URL
`github.com/chandsingh150108-stack/polyDae`, and the exact disclaimer in a dark ink notice bar:
**“Decision support only — not legal, financial, or official eligibility advice, and not a
government determination. Scheme rules change; verify with the official authority before
applying.”**

## User flow worth showing

**Open case workspace → local note normalization proposes facts → human accepts/edits/rejects
each fact → deterministic rule trace with policy citation → immutable decision + audit chain.**
Scenes 2–4 use real screenshots from the committed UI (`SYN-CASE-01` and decision
`dec_44fd47cb05c8`), not rebuilt mockups.

## Planning rubric (Step 1)

1. **What is it?** Local-first, auditable eligibility copilot for PMEGP + Stand-Up India; local LLM
   proposes facts, authored JSON rules decide, humans review every fact.
2. **Most impressive claim?** “The LLM doesn’t get to decide” / “policy quote matched verbatim;
   threshold manually reviewed” — the model is deliberately boxed out of the decision.
3. **Visual hook?** Warm editorial paper + teal stamp ◆ + the real policy-citation card with its
   indigo verbatim-match badge.
4. **What actual UI to show?** Case-workspace proposed fact card (`llm` provenance, per-fact
   actions), Rule R01 citation card, and audit hash chain + limitation notice.
5. **Shortest satisfying video?** ~24.6s: hook, propose, decide, audit, close.
6. **Tone?** Preset: `polished`. Direction: “quiet editorial policy dossier film; exact, warm,
   evidence-forward, zero hype.”
7. **Audio feel?** Steady clean corporate bed (Sascha Ende vol-12, 109.96 BPM) at low volume, with
   5 restrained, low/medium-HF SFX hits; subtle music-reactive paper glow.
8. **Share caption?** See `share-copy.txt` — “polyDae: local-first eligibility decisions you can
   trace. A local LLM proposes facts; humans accept each one; authored rules and verified policy
   citations decide. Synthetic demo data only.”
9. **User flow?** Open case note → local Ollama proposes facts → per-fact accept/edit/reject →
   rule trace + policy citation → immutable decision + audit chain.

## Tone

- **Preset:** `polished`
- **Creative direction:** quiet editorial policy-dossier film with real UI exhibits on warm paper
- **Interpretation:** slow confidence, generous holds, crisp type-led reveals, no jokes, no hype,
  no visual clutter; editorial push-slide transitions plus one blur-crossfade wind-down.

## Format: landscape — 1920×1080, 30 fps
## Duration: 25.00 seconds

## Visual identity (from the project)

- Background: `#f4f0e6` (app `--bg`)
- Surface: `#fffdf8` (app `--surface`), `#faf6ed` (app `--surface-2`)
- Text: `#1b2430` (app `--ink`), `#394453` (`--ink-soft`), `#566170` (`--muted`)
- Accent: `#0c665f` (`--teal`) / `#084d48` (`--teal-dark`); secondary `#35348f` (`--indigo`) /
  `#e9e9f8` (`--indigo-soft`); highlight `#fde68a` (`--highlight`); success `#145c36` /
  `#e0f2e6`; warning `#7c4308` / `#fbefd8`; hairline `#d9cfbd`
- Display font: **Newsreader** (open stand-in for app’s Iowan/Palatino/Georgia serif; bundled in
  `composition/assets/fonts/`)
- Body font: **Inter** (app CSS declares Inter first; bundled with HyperFrames)
- Data/mono font: **JetBrains Mono** (bundled; stands in for app mono stack)
- Strongest visual element: exact point-source policy citation card with the “policy quote matched
  verbatim; threshold manually reviewed” badge, and the warm paper/teal system.

## Share copy (draft)

polyDae: local-first eligibility decisions you can trace. A local LLM proposes facts; humans
accept, edit, or reject each one; authored rules and verified policy citations decide. Synthetic
demo data only.

## Audio direction

- **Role:** steady clean procedural bed; restrained professional accents
- **Music:** `happy-beats-business-moves-vol-12-by-ende-dot-app.mp3` (Sascha Ende, ende.app,
  CC BY 4.0), 109.96 BPM, trimmed to 25.00s at volume 0.34, fade-in 0.8s, fade-out 1.6s
- **Music treatment:** start at 0; bed sits under whole film; low volume; no drops; fade out under
  the final disclaimer
- **Music cue guidance:** bundled preset
  `assets/music/cues/happy-beats-business-moves-vol-12-by-ende-dot-app.music-cues.md`; use strong
  cues at **8.74s** (scene 3 transition / rules reveal), **18.56s** (scene 5 transition / close),
  **19.66s** (wordmark land); beat grid windows: scene 2 transition 3.27s, fact-card land 4.39s,
  per-fact chip ticks 5.34 / 6.00 / 6.56s, rule badge 10.93s, tri-state chips 11.46 / 12.02 /
  12.55s, scene 4 transition 14.20s.
- **Audio-reactive treatment:** subtle; a warm radial paper glow behind the scenes breathes with
  per-frame RMS/bass from the music (extra data extracted with
  `extract-audio-data.py` → `assets/music/audio-data-25s.json`); no waveform/equalizer visuals,
  no strobing.
- **SFX posture:** sparse (5 hits), low/medium HF risk, motion-matched, 0.4–0.7 volume
- **Audio-coupled moments:** warm bong on ◆ start; soft thud on fact-card land; UI click on
  per-fact chip entry; resonant bell on the policy badge stamp; soft bell on outro wordmark land.
- **Restraint rule:** never let audio mask the on-screen copy; no drums-forward montage energy; no
  comedic cues.

## Storyboard

### Scene 1 — Hook / “The LLM doesn’t get to decide.” — 0.00–3.30s (3.30s)
Warm paper ground with faint hairline grid and a large translucent ◆ watermark drifting slowly.
Top-left ◆ polyDae brand; top-right mono “SYNTHETIC DEMO · v0.1”. Headline in Newsreader 156px:
“The LLM” / “doesn’t get to” / “decide.” word-by-word blur-in; “decide.” in teal italic with a
soft amber marker sweep. Subline resolves at ~1.3s: “A local-first, auditable eligibility copilot.”
Small mono footer: “policy → rules → decision → audit”.
Sequential/interaction: yes — word-by-word headline reveal; marker sweep on “decide.”
Audio intent: confident opening; warm bong + music bed enters.
Audio-coupled idea: bong at 0.25s; glow breathes with RMS.
Music: vol-12 bed from 0.
Transition mood: clean editorial push slide → Scene 2 at 3.30s.

### Scene 2 — “A local model proposes facts.” — 3.30–8.74s (5.44s)
Left: mono kicker `01 · LOCAL LLM NORMALIZATION`; Newsreader headline “A local model proposes
facts.”; teal/ink line “Nothing is auto-accepted.”; three small pill chips `accept` / `edit` /
`reject` tick in on beats 5.34 / 6.00 / 6.56s; small UI-grounded note “No bulk acceptance — review
each fact individually.” and mono footnote `qwen2.5:1.5b · Apache-2.0 · loopback only`.
Right: real UI screenshot of the `applicant_category` fact card (`provenance: llm`, `proposed`,
value `woman`, accept/edit/reject forms) on a white card with hairline border and soft shadow;
slides/lands on beat 4.39s; caption “real UI · SYN-CASE-01”.
Sequential/interaction: yes — fact card lands first, then three action chips one per beat.
Audio intent: light procedural momentum; soft card-land thud; tiny click when action chips pop.
Audio-coupled idea: card land 4.39s; chip ticks 5.34 / 6.00 / 6.56s; music RMS subtly drives glow.
Music: vol-12 bed continues.
Transition mood: clean push slide → Scene 3 at 8.74s (strong cue).

### Scene 3 — “Rules decide.” — 8.74–14.20s (5.46s)
Left: mono kicker `02 · AUTHORED RULES`; huge Newsreader “Rules decide.”; supporting line “Nine
authored JSON rules for PMEGP and Stand-Up India. SISFS is archived and read-only.”; compact
tri-state chips `PASS` / `FAIL` / `UNKNOWN` tick in on beats 11.46 / 12.02 / 12.55s.
Right: real UI screenshot of Rule R01 citation card (`PASS`, verbatim quote, rule/hash metadata)
lands with the beat; at 10.93s an enlarged indigo stamp slides up underneath:
**“§ policy quote matched verbatim; threshold manually reviewed”** (exact UI badge copy).
Sequential/interaction: yes — rule card lands, badge stamp locks in at 10.93s, chips tick after.
Audio intent: the policy stamp is the payoff; resonant soft bell; music strong cue.
Audio-coupled idea: strong-cue transition at 8.74s; badge bell at 10.93s; chip ticks on beats.
Music: vol-12 bed continues; no volume jump.
Transition mood: clean push slide → Scene 4 at 14.20s.

### Scene 4 — “Immutable decisions.” — 14.20–18.56s (4.36s)
Left: mono kicker `03 · DECISION & AUDIT`; Newsreader headline “Immutable decisions.”; supporting
line “Overrides append. Nothing edits the record.”; small honest footnote “Audit limitation: not tamper-proof against local root.”
Right: real UI crop of the audit hash chain section showing `chain verified · 39 events checked`,
the warning `AUDIT LIMITATION` box, and event rows; slides in from right and settles.
Sequential/interaction: yes — audit exhibit lands; footnote accents last.
Audio intent: calm weight, no fanfare; music bed carries; subtle pulse in glow.
Audio-coupled idea: soft card-land accent at 14.6s; glow breathes with bass.
Music: vol-12 bed continues.
Transition mood: soft blur crossfade wind-down → Scene 5 at 18.56s (strong cue).

### Scene 5 — Outro / “LLM proposes. Rules decide.” — 18.56–25.00s (6.44s)
Blur-crossfade into clean warm paper. ◆ mark and **polyDae** wordmark land at 19.66s (strong cue),
followed by the line **“LLM proposes. Rules decide.”** and mono repo URL
`github.com/chandsingh150108-stack/polyDae`. Bottom: dark ink notice bar with exact disclaimer:
“Decision support only — not legal, financial, or official eligibility advice, and not a
government determination. Scheme rules change; verify with the official authority before
applying.” Small footer: “Working prototype · synthetic demo data only”.
Sequential/interaction: yes — logo/wordmark lands, repo URL fades up, disclaimer bar rises.
Audio intent: resolved payoff; soft bell on wordmark; music fades out under disclaimer.
Audio-coupled idea: soft bell at 19.66s; final fade 22.96–25.00s.
Music: vol-12 bed fades out.
Transition mood: final hold on poster-ready end frame.

**Music mood for this video:** steady clean corporate/editorial bed, restrained and warm.
**Audio summary:** warm clean bed + five soft, low-HF motion-matched hits; subtle paper-glow
breathing with RMS/bass, never competing with text.
