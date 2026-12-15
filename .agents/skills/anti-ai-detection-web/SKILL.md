---
name: anti-ai-detection-web
description: >-
  Audit and harden webpages across prose, rhetorical structure, visual/interaction design, DOM/CSS/JS hygiene, and epistemic provenance to eliminate AI-slop fingerprints and maximize authentic engineering credibility. Use when auditing, rewriting, or reviewing web pages, landing copy, or UI components.
---

# Authentic Web Engineering & Anti-AI-Slop Audit

Harden webpages across five layers while preserving `audit_release.py`, CSP rules, and `02-scientific-integrity.md` parity. Never use synonym-spinners or artificial stylistic quirks that degrade technical clarity.

## 1. Prose, Rhetoric & Information Gain (Text Layer)
- **Domain-Appropriate Precision:** Write crisp, concrete technical prose anchored in real repo files, scripts, hardware/runtime limits, and failure modes. Vary sentence structure naturally without forcing gimmicky short fragments.
- **Ban Rhetorical Crutches (Higher Priority Than Single Words):** Eliminate negative parallelism ("Not just X—it's Y"), participial filler tails (", enabling seamless...", ", ensuring robust..."), throat-clearing openers, and uniform 2-sentence abstract blurbs across sections.
- **Purge Obvious Tell-Words & Taglines:** Strip `delve`, `tapestry`, `beacon`, `testament`, `landscape`, `paramount`, `crucial`, `unlock`, `elevate`, `supercharge`, `seamless`, `robust`, `harness`, `cutting-edge`, `empower`, `foster`, `moreover`, `furthermore`. Avoid repeated em-dash (`—`) marketing taglines in `<title>` and headings.

## 2. Visual & Interaction Craft (Break Convergence)
- **Eliminate Visual Clichés:** Ban purple/indigo/cyan radial hero blooms, `bg-gradient-to-r` CTA buttons, gradient-clipped headline words, neon `text-glow-*` / `box-shadow` glows, decorative dot/noise overlays, and gratuitous `animate-fade-up` reveals.
- **Break Vertical & Card Symmetry:** Do not repeat identical `eyebrow -> H2 -> 2-sentence blurb -> 3-card grid` structures down the page. Use functional domain layouts (data tables, compact status lists, interactive stages) matched to the content.
- **Verify Real Edge States:** Confirm loading, error, empty, mobile (375px), and keyboard focus states work cleanly. Zero phantom forms or silent mock-fallback `try/catch` blocks masking errors as live output.

## 3. Code, CSS & DOM Hygiene
- **Eliminate Multi-Turn Patch Drift:** Remove inline `style="..."` overrides fighting stylesheet tokens, dead hidden CSS rules, unused custom properties, and duplicated raw `<svg>` blocks where shared helpers or minimal symbols fit.
- **Strip Agent Scaffolding:** Remove all-caps LLM banner comments (`<!-- ═══ SECTION ... ═══ -->`) and obvious line-by-line narration comments. Keep concise, purposeful structural comments only where they aid navigation.
- **Safe Refactoring Rule:** Before renaming or deleting any CSS class, grep HTML, JS, CSS, and `tests/` for references, and rebuild compiled CSS (`npm run build:css` if applicable).

## 4. Provenance & Epistemic Parity
- **Strict Data-to-Badge Parity:** Every `Measured`, `Verified`, `Hermetic`, or `Production Ready` label must match underlying JSON/artifact truth (`is_reference_projection`, test logs, release state). Label simulated or future items explicitly (`Reference Profile`, `Planned`).
- **Verifiable Authorship:** Include `<meta name="author">`, `<link rel="author">`, accurate Open Graph tags (with real screenshot `og:image`), and visible links to primary repo artifacts and known limitations. Respect strict CSP (`<script>` rules in `audit_release.py`).

## 5. Deterministic Verification Gate
1. Grep target HTML/JS/CSS for banned tell-words, scaffolding banner comments, `bg-gradient-`, `glow-`, and dead CSS selectors.
2. Verify badge claims against `results/benchmark_summary.json` and release status.
3. Rebuild minified assets if needed, then run `python scripts/audit/audit_release.py`, `python scripts/audit/run_all_audits.py`, and `pytest`.
