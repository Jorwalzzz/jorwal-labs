---
name: frontend-obsidian-lab
description: "Enforce the Precision Scientific Workbench design system for bionemo-nim-benchmark UI interfaces: restrained neutral surface stepping, muted semantic accents without neon glows, anti-AI-slop layout guardrails, Instrument Sans / IBM Plex Sans / IBM Plex Mono typography with tabular-nums, WCAG 2.2 AA contrast, zero-emoji inline SVG iconography, strictly relative paths (./...), and 1440x900 / 390x844 responsive viewport verification."
---

# Precision Scientific Workbench Design System

This skill governs all frontend interface development, styling, and visual audit procedures for `index.html`, `cockpit.html`, and custom UI components within the `bionemo-nim-benchmark` project.

## 1. Color Palette Tokens

The UI adheres to a restrained, publication-grade neutral palette (90% neutral ink/surface, 10% semantic accent). Avoid neon glows and multi-color rainbow borders:

| Token Name | Hex Code | Semantic Role | Usage Guidance |
| :--- | :--- | :--- | :--- |
| **Canvas** | `#090B0E` (Light: `#F8FAFC`) | Deepest Background | Primary `<body>` and full-viewport background |
| **Surface** | `#101318` (Light: `#FFFFFF`) | Card & Panel Background | Benchmark panels, workspace panes, tables |
| **Surface Elevated** | `#161A22` (Light: `#F1F5F9`) | Header / Active Surface | Flush sticky headers, active tabs, dialogs |
| **Border Hairline** | `#232833` (Light: `#E2E8F0`) | Structural Borders | Crisp 1px panel dividers and table rules |
| **Signal Green** | `#10B981` / `#34D399` | Measured GPU / NIM Data | Measured badges, GPU bars, primary actions (no text/box neon glow) |
| **Bio Cyan** | `#38BDF8` (Light: `#0284C7`) | Interactive Focus & Links | Active tabs, focus rings, secondary technical links |
| **CPU Ember** | `#F59E0B` / `#D97706` | Baseline / Illustrative | CPU baseline bars, dashed illustrative badges |
| **Text Primary** | `#F1F5F9` (Light: `#0F172A`) | High-contrast Ink | Headings, table figures, labels |
| **Text Secondary** | `#94A3B8` (Light: `#475569`) | Muted Metadata | Units, citations, benchmark notes |

## 1b. Anti-AI-Slop Architectural Guardrails (Mandatory)
- **No Decorative Noise:** Never add ambient radial blooms (`.ambient-bloom`), film grain overlays, background hero grids, or neon `box-shadow` glows.
- **Flush Architectural Navigation:** Use a full-width, flush top bar with a `1px` bottom border—never a floating centered pill navbar.
- **Editorial Copy & Hierarchy:** Never use `01` + `Title // Subtitle` slash headings or repeat the same headline statistic across consecutive bands. Lead with concise scientific specs and data-dense tables/charts.
- **Non-Blocking Workspace:** Never auto-open onboarding/tour modals on initial page load; expose them via an explicit header button. Ensure status banners and action buttons use non-overlapping flex/grid layouts with `min-width: 0`.
- **Native OS Cursor:** Never override the pointer with custom SVG reticle cursors.
- **5-Layer Audit Workflow:** For prose, rhetorical crutches, code/DOM hygiene, and provenance checks, activate `.agents/skills/anti-ai-detection-web/SKILL.md`.

## 2. Typography & Numeric Precision
- **Display & Headings:** `Instrument Sans`, `IBM Plex Sans`, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif. Used for headline titles, hero statistics, section headers.
- **Interface & Prose:** `IBM Plex Sans`, -apple-system, BlinkMacSystemFont, sans-serif. Used for body text, button labels, documentation, tooltip copy.
- **Metrics, Latency & Code:** `IBM Plex Mono`, ui-monospace, SFMono-Regular, Menlo, monospace.
- **Mandatory Tabular Alignment:** All numeric values, latencies, speedups, and table cells must enforce `font-variant-numeric: tabular-nums;` to prevent layout jitter during dynamic updates.

## 3. Strict Zero-Emoji Iconography Rule
- **No Emoji in UI Controls:** Never use Unicode emoji (e.g. ⚡, 🧬, 🚀, 🧪, 🔬) as interface icons or buttons.
- **Inline SVG Standards:** All icons must be clean, inline `<svg>` elements with:
  ```html
  <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <!-- SVG paths -->
  </svg>
  ```
- **Accessibility:** Interactive icon buttons without adjacent text must include `aria-label="<Action Description>"` or an enclosed `<title>` tag. Decorative icons alongside text must have `aria-hidden="true"`.

## 4. Accessibility & WCAG 2.2 AA Compliance
- **Contrast Baseline:**
  - Normal text ($< 18\text{pt}$): Minimum contrast ratio of **$4.5:1$** against background.
  - Large text ($\ge 18\text{pt}$ or bold $\ge 14\text{pt}$): Minimum contrast ratio of **$3.0:1$**.
  - Interactive UI controls and focus rings: Minimum contrast ratio of **$3.0:1$**.
- **Form Controls:** Every `<input>`, `<select>`, and `<textarea>` must have an associated `<label for="id">` or explicit `aria-label`.
- **Keyboard Navigation:** All clickable elements must be focusable (`tabindex="0"`) with a visible focus outline: `focus-visible:ring-2 focus-visible:ring-[#5CE1FF] focus-visible:outline-none`.

## 5. GitHub Pages Path Discipline
- **Relative Path Mandate:** All asset references in HTML, CSS, and JS files must be relative:
  - Valid: `href="./css/cockpit.css"`, `src="./js/cockpit.js"`, `fetch("./results/benchmark_summary.json")`
  - Invalid: `href="/css/cockpit.css"`, `src="/js/cockpit.js"`, `fetch("/results/benchmark_summary.json")`
- **Subpath Safe:** The site is deployed at `https://jorwalzzz.github.io/bionemo-nim-benchmark/`. Root-relative paths point to the domain root and break immediately.

## 6. Viewport Validation Matrix
Before releasing UI changes, verify visual layouts across both standard test viewports:
- **Desktop Viewport:** `1440 × 900` px (Primary cockpit workstation layout)
- **Mobile Viewport:** `390 × 844` px (iPhone 14 / modern mobile layout)
- **Verification Command:**
  ```powershell
  python scripts/audit/audit_release.py
  ```
