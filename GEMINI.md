# JORWAL-LABS / BIONEMO-NIM-BENCHMARK: CANONICAL WORKSPACE CONSTITUTION

This document establishes project-wide invariants operating at highest workspace precedence across all Antigravity agent sessions.

## 1. Zero-Placeholder Law (Non-Negotiable)
- **Strictly Banned:** `// TODO`, `# ... rest of implementation`, `pass` stubs, truncated functions, elided imports, or mock placeholder logic where functional code is expected.
- **Pass-1 Completeness:** Every file authored or edited must be 100% complete, fully implemented, syntactically valid, and immediately runnable.
- **Surgical Changes:** Make exact, minimal edits without destroying working logic or substituting full blocks with summary comments.

## 2. GitHub Pages Relative Path Discipline (`./`)
- **Strictly Relative Paths:** Every internal URL reference (`href`, `src`, `data-*`, `fetch()`, `url()`) across `index.html`, `cockpit.html`, CSS, and JavaScript MUST use strictly relative paths (`./css/...`, `./js/...`, `./data/...`, `./assets/...`).
- **Forbidden Root Paths:** Root-relative paths (`/css/...`, `/assets/...`) are strictly forbidden. The production deployment is hosted under the subpath `https://jorwalzzz.github.io/jorwal-labs/bionemo/`. Root-relative paths resolve to `jorwalzzz.github.io/` and result in broken HTTP 404 asset requests.

## 3. Mandatory Terminal Proof Gate
- Never declare a task complete without executing terminal verification and confirming exit code `0`.
- Release Gate Command:
  ```powershell
  python scripts/audit/audit_release.py
  ```
- Before delivering changes to web assets or scientific metrics, this audit must pass with 0 errors and 0 warnings.

## 4. Epistemic Tagging: Measured vs. Illustrative
- **Measured (Empirical Telemetry):** Reserved strictly for real local/CI execution telemetry recorded in `results/benchmark_summary.csv` (`cpu_is_mock=False` for physical host CPU measurements, or `nim_is_mock=False` / `diffdock_is_mock=False` for real live NVIDIA NIM responses). Rendered as solid green badges (`#76F5A2` or `#059669` light-mode WCAG `>=4.5:1`, `background: rgba(16, 185, 129, 0.15)`).
- **Illustrative (Reference Projection / Demo):** Applies to all H100 80GB SXM5 / AMD EPYC 7763 reference projection metrics (`results/benchmark_summary.json`, `54.1x` GeoMean, `54.8x` Mean, `58.9x` 1-complex cycle `32.40s -> 0.55s` saving `88.5h / 10k`, `60.6x` 5-workload aggregate `313.50s -> 5.170s`), simulated token streams, deterministic fallbacks, and synthetic backbones. Rendered as dashed ember badges (`#FF8A4C` / `#B45309` light-mode WCAG `>=4.5:1`, `border: 1px dashed rgba(255, 138, 76, 0.5)`).
- Never label simulated, interpolated, or reference-projected metrics as "Measured".

## 5. Scientific Parity & Regulatory Attribution
- **Single Source of Truth:** All reference projection speedup metrics, geometric means (`54.1x`), 5-workload aggregate (`60.6x`), representative cycle (`58.9x`), and campaign hours saved (`88.5h / 10k`) must derive directly from `results/benchmark_summary.json`.
- **License & Tests:** Preserve the `AGPL-3.0-only` license notices (`https://github.com/Jorwalzzz/jorwal-labs`) and ensure 100% of the collected hermetic pytest suite passes across public views (without stale hardcoded test counts).
- **Mandatory Trademark Disclaimer:** The full legal notice must appear on all public entrypoints:
  > **NVIDIA Trademark & Non-Affiliation Notice:** NVIDIA, BioNeMo, NIM, TensorRT, and Hopper are trademarks and/or registered trademarks of NVIDIA Corporation in the United States and other jurisdictions. This open-source benchmark suite, web interface, and research evaluation are independently developed by Aarav Jorwal and are not sponsored, endorsed, certified, or affiliated with NVIDIA Corporation.
