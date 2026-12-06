---
name: audit
description: Non-destructive workspace audit running audit_release.py and run_all_audits.py to verify path safety, WCAG 2.2 AA accessibility, and scientific metric parity.
---

# /audit Skill: Unified Workspace & Release Audit

Execute this skill whenever `/audit` is invoked or before releasing `BIONEMO` changes. It performs non-destructive verification across static assets, WCAG accessibility, and scientific metric parity.

## Execution Procedure

1. Verify working directory is repository root (`C:\Users\jorwa\Documents\antigravity\BIONEMO`).
2. Run the unified release audit and full audit suite (via `run_checks` or `run_command`):
   ```powershell
   .venv\Scripts\python.exe scripts\audit\audit_release.py
   .venv\Scripts\python.exe scripts\audit\run_all_audits.py
   ```
3. Report results concisely:
   - **Path Safety:** `index.html`, `cockpit.html` (`./...` relative paths strictly enforced)
   - **WCAG 2.2 AA:** `alt` tags, `aria-label`, `<label for>`, `html[lang]`
   - **Scientific Parity:** `results/benchmark_summary.json` parity
4. Gate verdict:
   - Exit `0`: `Release Gate: PASS — READY FOR RELEASE`
   - Non-zero: `Release Gate: BLOCKED` with exact file, line, and fix. Zero files are modified during `/audit`.
