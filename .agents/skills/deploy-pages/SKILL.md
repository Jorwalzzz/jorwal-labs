---
name: deploy-pages
description: Safe production release to GitHub Pages requiring audit pass, forbidding force-pushes, merging into main, and verifying live URL markers.
---

# /deploy-pages Skill: Safe Production Release to GitHub Pages

Execute this skill whenever `/deploy-pages` or `/deploy` is invoked to publish benchmark updates to `https://jorwalzzz.github.io/bionemo-nim-benchmark/`.

## Deployment Safety Protocol

1. **Pre-Deployment Release Gate Audit:**
   ```powershell
   git status --porcelain
   .venv\Scripts\python.exe scripts\audit\audit_release.py
   ```
   **CRITICAL GATE:** If `audit_release.py` returns any errors or warnings, **ABORT IMMEDIATELY**.
2. **Safe Git Branch Merge:**
   - Run `git fetch origin`, checkout `main`, and merge `--no-ff <feature-branch> -m "release: update benchmark artifacts and release cockpit"`.
   - **STRICT RULE:** Never use `git push --force` or `--force-with-lease`. Note that `pre_command_gate.py` guards direct `git push` to `main` unless explicitly confirmed/executed by the user.
3. **Post-Deployment Live Verification:**
   ```powershell
   .venv\Scripts\python.exe scripts\audit\audit_live_site.py
   .venv\Scripts\python.exe scripts\verify_live_cockpit.py
   ```
   Confirm HTTP 200 and live presence of `BioNeMo NIM`, hermetic test badge parity, `GNU Affero General Public License v3.0`, and `NVIDIA Trademark & Non-Affiliation Notice`.
