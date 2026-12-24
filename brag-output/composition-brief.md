# HyperFrames Composition Brief: polyDae

## Objective

Create a 25.00-second launch-style brag video for **polyDae**, a local-first, auditable eligibility
copilot for MSME/startup schemes: the LLM proposes facts, humans accept/edit/reject each fact,
and authored JSON rules with verified policy citations decide.

## Output

- Composition directory: `brag-output/composition/`
- Rendered video: `brag-output/brag.mp4`
- Format: landscape — 1920×1080, 30 fps
- Duration: **25.00 seconds** (within 15–25s)

## Source Material

- Project root: `polyDae repository root`
- Primary files read: `README.md`, `web/static/css/app.css`, `web/templates/*.html`,
  `docs/DEMO.md`, `docs/LINKEDIN.md`, `rules/**/*.json` (summary), `docs/screenshots/*.png`
- Product name: **polyDae**
- Tagline / strongest claim: “The LLM doesn’t get to decide.” / “A local-first, auditable
  eligibility copilot for MSME/startup schemes.”
- Key UI or visual moment to recreate: real polyDae screenshots — proposed fact card with
  `provenance: llm` + `proposed`, Rule R01 citation card with exact badge, audit hash chain with
  `chain verified · 39 events checked` and limitation notice.
- Copy that must appear verbatim:
  - `policy quote matched verbatim; threshold manually reviewed` (preceded by § badge)
  - `No bulk acceptance — review each fact individually.`
  - `detects local row edits unless the chain is recomputed; no external anchor; not tamper-proof
    against local root` (shown as honest footnote, faithful paraphrase allowed on screen)
  - Exact disclaimer: `Decision support only — not legal, financial, or official eligibility
    advice, and not a government determination. Scheme rules change; verify with the official
    authority before applying.`
  - Repo URL: `github.com/chandsingh150108-stack/polyDae`

## Creative Direction

- Tone preset: `polished`
- Creative direction: quiet editorial policy-dossier film; real UI exhibits on warm archival paper
  with teal ink, indigo policy stamps, and one amber highlighter accent
- Interpretation: slow confidence, generous holds, crisp type-led reveals, no jokes, no hype, no
  visual clutter; editorial push-slide transitions plus one blur-crossfade wind-down
- Angle: “The LLM doesn’t get to decide.” Every scene proves the separation: local model proposes
  → human reviews each fact → authored rules decide → citation + audit record explain why.
- Hook: paper ground, drifting ◆ watermark; huge Newsreader headline “The LLM doesn’t get to
  decide.” with “decide.” in teal italic + amber marker sweep.
- Outro / punchline: `polyDae` wordmark + “LLM proposes. Rules decide.” + repo URL + exact
  disclaimer in an ink notice bar.
- Avoid:
  - Generic SaaS language (“streamline”, “supercharge”, “revolutionize”)
  - Abstract filler visuals, AI robots, neon dark tech, purple gradients, emoji
  - Fake metrics or claims beyond the project; no “official”, “approved”, “tamper-proof”

## Visual Identity

- Background: `#f4f0e6`; surface `#fffdf8`; surface 2 `#faf6ed`
- Text: `#1b2430`; soft `#394453`; muted `#566170`
- Accent: teal `#0c665f` / `#084d48` / soft `#dff1ee`; indigo `#35348f` / soft `#e9e9f8`;
  amber `#fde68a`; success `#145c36` / `#e0f2e6`; warning `#7c4308` / `#fbefd8`; hairline `#d9cfbd`
- Display font: Newsreader (woff2 in `assets/fonts/`; open stand-in for app’s Iowan/Palatino/Georgia)
- Body font: Inter (bundled; first sans in app CSS)
- Mono font: JetBrains Mono (bundled; stands in for app mono stack)
- Visual references from the project: `assets/ui/fact-card-llm.png`, `assets/ui/rule-citation.png`,
  `assets/ui/audit-crop.png`, `assets/ui/case-workspace.png`; actual app colors and typography from
  `web/static/css/app.css`

## Storyboard

Use the storyboard in `brag-output/brag-plan.md` as the creative contract.

Scene summary:
1. **Hook / “The LLM doesn’t get to decide.”** — 0.00–3.30s — paper + grid + drifting ◆; brand;
   word-by-word serif hook; subline; mono process footer.
2. **“A local model proposes facts.”** — 3.30–8.74s — left copy + accept/edit/reject chips; right
   real fact-card exhibit lands on beat 4.39s; exact UI note.
3. **“Rules decide.”** — 8.74–14.20s — left headline + 9-rules copy + PASS/FAIL/UNKNOWN chips;
   right real R01 citation card + enlarged exact policy badge stamp at beat 10.93s.
4. **“Immutable decisions.”** — 14.20–18.56s — left copy + honest audit-limitation footnote; right
   real audit hash-chain crop (chain verified + limitation notice + rows).
5. **Outro** — 18.56–25.00s — blur crossfade; ◆ + polyDae wordmark; “LLM proposes. Rules decide.”;
   repo URL; exact disclaimer bar; footer.

## Audio

- Audio role: warm clean procedural bed + sparse professional accents
- Audio arc: music enters softly at 0.3s; steady bed; soft bell on logo; gentle fade-out under
  final disclaimer
- Music: `assets/music/happy-beats-business-moves-vol-12-by-ende-dot-app.mp3` (Sascha Ende,
  ende.app, CC BY 4.0; 109.96 BPM; trim 25.00s; data-volume 0.34; fade-in 0.8s; fade-out 1.6s)
- Music treatment: constant low bed, no drops; final fade 22.96–25.00s
- Music cue guidance: bundled preset
  `<skill-dir>/assets/music/cues/happy-beats-business-moves-vol-12-by-ende-dot-app.music-cues.md`
  (also copy preset JSON/MD into composition assets/music/cues/ for reference). Strong cues:
  8.74s (scene 3 transition), 18.56s (scene 5 transition), 19.66s (wordmark land), 22.93s (late
  reinforce). Beat grid: 3.27s scene 2, 4.39s fact card, 5.34/6.00/6.56 action chips, 10.93s
  policy badge, 11.46/12.02/12.55 tri-state chips, 14.20 scene 4.
- Audio-reactive treatment: subtle; persistent radial paper glow `#paper-glow` behind scenes
  breathes in scale/opacity with per-frame RMS + bass from `assets/music/audio-data-25s.json`
  using `tl.call` per frame; no equalizers/waveforms/strobing
- Audio-coupled moments:
  - Scene 1 — ◆ mark + hook land; `interface/bong_001.ogg` at 0.25s, volume 0.45
  - Scene 2 — real fact card lands at 4.39s; `impact/impactSoft_medium_003.ogg` at 4.34s, vol 0.50
  - Scene 2 — action chips tick on beats; `interface/click_003.ogg` at 5.34s, vol 0.65
  - Scene 3 — enlarged policy badge stamp lands at 10.93s; `impact/impactBell_heavy_000.ogg` at
    10.93s, vol 0.42
  - Scene 5 — wordmark lands at 19.66s; `impact/impactBell_heavy_003.ogg` at 19.62s, vol 0.38
- SFX selection guidance: sparse, low/medium-HF risk; warm accents; no comedic or chaotic cues
- SFX analysis guidance: `<skill-dir>/assets/sfx/sfx-analysis.md`; selected files already copied
  into `composition/assets/sfx/`
- Exact SFX choice: HyperFrames may adjust timing/volume slightly to match the implemented
  animation; keep the sparse 5-hit palette.
- Audio files: already under `composition/assets/music/` and `composition/assets/sfx/`

## Hyperframes Instructions

Use the current HyperFrames workflow (already scaffolded in `brag-output/composition/`). Follow the
HyperFrames contract: root timeline paused and registered on `window.__timelines["main"]`;
deterministic GSAP (`fromTo`, no `Math.random`/`Date.now`/repeat -1); CSS end-state layout; scene
transitions: push-slide for scenes 1→2, 2→3, 3→4, and blur crossfade for 4→5; entrance animation
on every scene element; no element exit animations except the allowed scene transitions and final
fade; no `class="clip"` on scene divs in standalone composition; root `data-composition-id="main"`
`data-start="0"` `data-duration="25.00"` `data-width="1920"` `data-height="1080"`.

Requirements:
- Show real polyDae UI exhibits (screenshots in `assets/ui/`)
- Keep all text readable; use exact grounded copy; fix any `hyperframes check` contrast/layout
  errors (no `--no-contrast` bypass)
- Include the music + 5 SFX layer; wire the subtle audio-reactive `#paper-glow`
- Beat-lock major moments: scene 3 at 8.74s, scene 5 at 18.56s, wordmark at 19.66s; mark with
  `// beat-locked`; sequential chips/cards beat-grid marked
- HTML must remain local/offline: no remote fonts, scripts, images, or network fetches at render
  time; GSAP is local/bundled by HyperFrames (do not rely on external CDN if local copy available —
  the scaffold includes CDN script; HyperFrames compiler should bundle `gsap`; check lint/docs.
  Keep the template's script tag if HyperFrames expects it, or use local npm `gsap` dependency)
- Run `npx hyperframes check` before render (zero errors), snapshot key frames, render to
  `../brag.mp4` at delivery quality, bake best poster frame into `brag.jpg` and frame 0, write
  `share-copy.txt`
