#!/usr/bin/env python3
"""
Unified Release Audit Runner for bionemo-nim-benchmark (jorwal).

Executes static release audits, Playwright multi-viewport/theme verification,
`ruff check`, `bandit -ll`, Node `node --check`, and `node --test` sequentially
using the active Python interpreter (`sys.executable`), streams diagnostic logs on
failure, writes escaped Markdown to `$GITHUB_STEP_SUMMARY` when present, and
prints a copy-ready Markdown summary table.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

SUBPROCESS_TIMEOUT_S = 120


@dataclass
class SuiteResult:
    name: str
    target_rel: str
    exit_code: int
    duration_s: float
    highlights: str
    stdout: str
    stderr: str

    @property
    def status_badge(self) -> str:
        return "PASS" if self.exit_code == 0 else "FAIL"


def escape_markdown_cell(text: str) -> str:
    """Escape Markdown table delimiters and newlines safely for $GITHUB_STEP_SUMMARY."""
    cleaned = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return cleaned.replace("|", "\\|").strip()


def extract_highlights(label: str, stdout: str, stderr: str, exit_code: int) -> str:
    """Parse concise metrics from child stdout/stderr for the Markdown report."""
    combined = f"{stdout}\n{stderr}"

    if "audit_release.py" in label:
        match = re.search(r"Summary:\s*(\d+)\s*ERROR\(S\),\s*(\d+)\s*WARNING\(S\)", combined)
        if match:
            errs, warns = match.group(1), match.group(2)
            return f"{errs} errors, {warns} warnings (paths, WCAG, CSP, parity)"

    if "verify_viewports.py" in label:
        match = re.search(
            r"Total Checks:\s*(\d+)\s*\|\s*Passed:\s*(\d+)\s*\|\s*Failed:\s*(\d+)", combined
        )
        if match:
            total, passed, failed = match.group(1), match.group(2), match.group(3)
            return f"{passed}/{total} viewport-theme checks passed ({failed} failed)"
        if "Playwright is not installed" in combined:
            return "Playwright missing (`pip install playwright && playwright install chromium`)"

    if "ruff" in label:
        if exit_code == 0:
            return "Zero lint violations"
        m_found = re.search(r"Found\s+(\d+)\s+error", combined)
        if m_found:
            return f"{m_found.group(1)} lint issue(s) reported"
        return f"Ruff exited with code {exit_code}"

    if "bandit" in label:
        if exit_code == 0:
            return "Zero Medium/High security findings"
        return f"Bandit exited with code {exit_code}"

    if "node --test" in label:
        m_pass = re.search(r"pass\s+(\d+)", combined)
        m_fail = re.search(r"fail\s+(\d+)", combined)
        if m_pass and m_fail:
            return f"{m_pass.group(1)} passed, {m_fail.group(1)} failed"

    if exit_code != 0:
        first_err = next((line.strip() for line in stderr.splitlines() if line.strip()), "")
        if not first_err:
            first_err = next((line.strip() for line in stdout.splitlines() if line.strip()), "")
        return first_err[:90] if first_err else f"Exited with code {exit_code}"

    return "Completed cleanly"


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return env


def run_command_suite(name: str, target_rel: str, cmd: list[str], repo_root: Path) -> SuiteResult:
    """Execute a child command via subprocess with UTF-8 decoding and strict timeout."""
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            env=_subprocess_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        elapsed = time.perf_counter() - t0
        highlights = extract_highlights(target_rel, proc.stdout, proc.stderr, proc.returncode)
        return SuiteResult(
            name=name,
            target_rel=target_rel,
            exit_code=proc.returncode,
            duration_s=elapsed,
            highlights=highlights,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.perf_counter() - t0
        stdout_txt = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr_txt = exc.stderr if isinstance(exc.stderr, str) else f"Timed out after {SUBPROCESS_TIMEOUT_S}s"
        return SuiteResult(
            name=name,
            target_rel=target_rel,
            exit_code=124,
            duration_s=elapsed,
            highlights=f"Timed out after {SUBPROCESS_TIMEOUT_S}s",
            stdout=stdout_txt,
            stderr=stderr_txt,
        )
    except FileNotFoundError as exc:
        elapsed = time.perf_counter() - t0
        return SuiteResult(
            name=name,
            target_rel=target_rel,
            exit_code=127,
            duration_s=elapsed,
            highlights=f"Executable not found: {exc.filename}",
            stdout="",
            stderr=str(exc),
        )


def run_script_suite(name: str, script_path: Path, repo_root: Path) -> SuiteResult:
    rel_path = script_path.relative_to(repo_root).as_posix()
    if not script_path.exists():
        return SuiteResult(
            name=name,
            target_rel=rel_path,
            exit_code=127,
            duration_s=0.0,
            highlights=f"Missing script: `{rel_path}`",
            stdout="",
            stderr=f"FileNotFoundError: {script_path}",
        )
    return run_command_suite(name, rel_path, [sys.executable, str(script_path)], repo_root)


def run_js_syntax_suite(repo_root: Path) -> SuiteResult:
    """Validate syntax of all JS files under js/ using `node --check` without shell interpolation."""
    node_exe = shutil.which("node")
    if not node_exe:
        return SuiteResult(
            name="JS Syntax Check (node --check)",
            target_rel="js/**/*.js",
            exit_code=127,
            duration_s=0.0,
            highlights="Node.js executable not found in PATH",
            stdout="",
            stderr="node not found",
        )

    js_files = sorted((repo_root / "js").rglob("*.js")) if (repo_root / "js").exists() else []
    if not js_files:
        return SuiteResult(
            name="JS Syntax Check (node --check)",
            target_rel="js/**/*.js",
            exit_code=1,
            duration_s=0.0,
            highlights="No JS files found under js/",
            stdout="",
            stderr="Missing js/ files",
        )

    t0 = time.perf_counter()
    failures: list[str] = []
    for js_file in js_files:
        remaining = max(5.0, SUBPROCESS_TIMEOUT_S - (time.perf_counter() - t0))
        try:
            proc = subprocess.run(
                [node_exe, "--check", str(js_file)],
                cwd=str(repo_root),
                env=_subprocess_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=remaining,
                check=False,
            )
        except subprocess.TimeoutExpired:
            failures.append(f"{js_file.relative_to(repo_root).as_posix()}: timeout")
            break
        if proc.returncode != 0:
            failures.append(
                f"{js_file.relative_to(repo_root).as_posix()}: {proc.stderr.strip() or proc.stdout.strip()}"
            )

    elapsed = time.perf_counter() - t0
    if failures:
        return SuiteResult(
            name="JS Syntax Check (node --check)",
            target_rel="js/**/*.js",
            exit_code=1,
            duration_s=elapsed,
            highlights=f"{len(failures)}/{len(js_files)} JS file(s) failed syntax check",
            stdout="",
            stderr="\n".join(failures),
        )
    return SuiteResult(
        name="JS Syntax Check (node --check)",
        target_rel="js/**/*.js",
        exit_code=0,
        duration_s=elapsed,
        highlights=f"{len(js_files)}/{len(js_files)} JS modules passed syntax check",
        stdout=f"Checked {len(js_files)} JS files cleanly.",
        stderr="",
    )


def render_markdown_table(results: list[SuiteResult]) -> str:
    """Format audit results as a clean, copy-ready GitHub Flavored Markdown table."""
    lines = [
        "### Automated Release Verification Summary",
        "",
        "| Verification Suite | Target | Status | Duration | Key Findings |",
        "| :--- | :--- | :---: | :---: | :--- |",
    ]
    for res in results:
        lines.append(
            f"| {escape_markdown_cell(res.name)} | `{escape_markdown_cell(res.target_rel)}` | "
            f"**{res.status_badge}** | `{res.duration_s:.2f}s` | "
            f"{escape_markdown_cell(res.highlights)} |"
        )
    overall = "READY FOR DEPLOYMENT" if all(r.exit_code == 0 for r in results) else "BLOCKED — FIX FAILURES ABOVE"
    lines.extend(["", f"**Release Gate:** `{overall}`"])
    return "\n".join(lines)


def write_github_step_summary(markdown: str) -> None:
    """Append escaped Markdown summary to $GITHUB_STEP_SUMMARY when running in GitHub Actions."""
    summary_path_raw = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path_raw:
        return
    summary_path = Path(summary_path_raw)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with summary_path.open("a", encoding="utf-8", errors="replace") as fh:
        fh.write(markdown + "\n\n")


def find_repo_root() -> Path:
    """Resolve repository root directory reliably from current script location."""
    for p in Path(__file__).resolve().parents:
        if (p / "index.html").exists() and (p / "results").exists():
            return p
    return Path(__file__).resolve().parent.parent.parent


def main() -> int:
    repo_root = find_repo_root()
    audit_dir = repo_root / "scripts" / "audit"
    node_exe = shutil.which("node") or "node"

    results: list[SuiteResult] = []

    steps: list[tuple[str, str]] = [
        ("Static Path, WCAG, CSP & Parity", "script:audit_release.py"),
        ("Ruff Lint Check", "ruff"),
        ("Bandit SAST (-ll)", "bandit"),
        ("JS Syntax Check (node --check)", "js_syntax"),
        ("JS Unit Tests (node --test)", "js_test"),
        ("Playwright Multi-Viewport & Theme", "script:verify_viewports.py"),
    ]

    for label, kind in steps:
        print(f"[RUN] {label}...", flush=True)
        if kind == "script:audit_release.py":
            res = run_script_suite(label, audit_dir / "audit_release.py", repo_root)
        elif kind == "script:verify_viewports.py":
            res = run_script_suite(label, audit_dir / "verify_viewports.py", repo_root)
        elif kind == "ruff":
            res = run_command_suite(
                label,
                "ruff check",
                [
                    sys.executable,
                    "-m",
                    "ruff",
                    "check",
                    "src",
                    "tests",
                    "scripts",
                    "tools",
                    "serve_cockpit.py",
                    "run_benchmark.py",
                ],
                repo_root,
            )
        elif kind == "bandit":
            res = run_command_suite(
                label,
                "bandit -ll",
                [
                    sys.executable,
                    "-m",
                    "bandit",
                    "-r",
                    "-ll",
                    "src",
                    "tools",
                    "serve_cockpit.py",
                    "run_benchmark.py",
                    "scripts",
                    "-c",
                    "pyproject.toml",
                ],
                repo_root,
            )
        elif kind == "js_syntax":
            res = run_js_syntax_suite(repo_root)
        else:
            res = run_command_suite(label, "node --test", [node_exe, "--test"], repo_root)

        results.append(res)
        if res.exit_code != 0:
            print(f"\n--- DIAGNOSTIC LOG: {res.target_rel} (exit {res.exit_code}) ---")
            if res.stdout.strip():
                print(res.stdout.strip())
            if res.stderr.strip():
                print(res.stderr.strip(), file=sys.stderr)
            print("-" * 64 + "\n")

    markdown = render_markdown_table(results)
    write_github_step_summary(markdown)
    print("\n" + markdown + "\n")
    return 0 if all(r.exit_code == 0 for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
