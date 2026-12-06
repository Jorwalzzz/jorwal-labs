---
name: staged-build
description: Bounded staged feature engineering protocol decomposing changes into data contracts (Stage 1) and UI integration (Stage 2) with terminal verification gates.
---

# /staged-build Skill: Atomic Staged Feature Engineering

Execute this skill whenever `/staged-build` is invoked for multi-file features spanning backend schemas and frontend UI.

## Workflow Phases & Verification Gates

1. **Stage 0 — Baseline Audit:** Inspect `git status --short` and run `.venv\Scripts\python.exe scripts\audit\audit_release.py`.
2. **Stage 1 — Data Contracts, Schemas & Core Logic:**
   - Implement complete, zero-placeholder backend/data updates in `src/bionemo_benchmark/` and `results/benchmark_summary.json`.
   - Verify with `py_compile`, `ruff check`, and unit tests.
3. **Stage 2 — UI Components & Relative Path Integration:**
   - Update `index.html`, `cockpit.html`, `css/`, or `js/` using strictly relative `./...` paths and Obsidian Lab tokens (`#05070A`, `#76F5A2`, `#5CE1FF`, `#FF8A4C`).
   - Run `.venv\Scripts\python.exe scripts\audit\audit_release.py`.
4. **Stage 3 — End-to-End Release Gate:**
   - Re-run `audit_release.py` and targeted `pytest` after final edits, reporting exact exit codes and modified `file:///` links.
