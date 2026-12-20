"""Live FastAPI + Playwright end-to-end integration test for BioNeMo Cockpit."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_health(
    base_url: str, timeout_s: float = 45.0, proc: subprocess.Popen[bytes] | None = None
) -> dict[str, object]:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            stderr_out = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
            raise RuntimeError(f"Live FastAPI server exited early ({proc.returncode}): {stderr_out}")
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2.0) as resp:  # nosec B310
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
        time.sleep(0.25)
    stderr_tail = ""
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            _, err_bytes = proc.communicate(timeout=5)
            stderr_tail = err_bytes.decode("utf-8", errors="replace")[-800:]
        except subprocess.TimeoutExpired:
            proc.kill()
    raise RuntimeError(
        f"Live FastAPI server failed health check within {timeout_s}s: {last_err}\nstderr={stderr_tail}"
    )


@pytest.mark.browser
def test_live_fastapi_cockpit_e2e(tmp_path: Path, browser: Any) -> None:
    tmp_results = tmp_path / "results"
    tmp_data = tmp_path / "data"
    tmp_results.mkdir(parents=True, exist_ok=True)
    tmp_data.mkdir(parents=True, exist_ok=True)

    summary_src = REPO_ROOT / "results" / "benchmark_summary.json"
    if summary_src.is_file():
        shutil.copy2(summary_src, tmp_results / "benchmark_summary.json")

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{REPO_ROOT / 'src'}{os.pathsep}{REPO_ROOT}"
    env["PYTHONIOENCODING"] = "utf-8"
    env["DISABLE_TRIAL_LIMIT"] = "false"
    env["USE_MOCK"] = "true"
    env["RESULTS_DIR"] = str(tmp_results)
    env["AUTH_LEDGER_PATH"] = str(tmp_data / "users_auth.json")
    env["TRIAL_LEDGER_PATH"] = str(tmp_data / "trial_ledger.json")
    env["FEEDBACK_LEDGER_PATH"] = str(tmp_data / "feedback_submissions.json")
    env["BIONEMO_OWNER_AUTH_PATH"] = str(tmp_data / "owner_auth.json")
    env["BIONEMO_OWNER_BOOT_TOKEN_PATH"] = str(tmp_data / "owner_boot_token")
    env["DEMO_EVALUATOR_PASSWORD"] = os.environ.get(
        "DEMO_EVALUATOR_PASSWORD", "pytest-hermetic-demo-evaluator-2026"
    )

    runner_code = (
        "import importlib, os, uvicorn; "
        "from bionemo_benchmark.server import routes_campaign, serializers; "
        "app_mod = importlib.import_module('bionemo_benchmark.server.app'); "
        "res_dir = os.environ['RESULTS_DIR']; "
        "serializers.RESULTS_DIR = res_dir; "
        "serializers.ASSETS_DIR = os.path.join(res_dir, 'assets'); "
        "routes_campaign.RESULTS_DIR = res_dir; "
        f"uvicorn.run(app_mod.app, host='127.0.0.1', port={port}, log_level='warning')"
    )

    proc = subprocess.Popen(
        [sys.executable, "-c", runner_code],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    try:
        health = _wait_for_health(base_url, timeout_s=45.0, proc=proc)
        assert health.get("status") in {"ok", "healthy"}

        page = context.new_page()
        page.add_init_script("localStorage.setItem('bionemo_guide_seen', 'true');")

        console_errors: list[str] = []
        http_errors: list[str] = []
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on(
            "response",
            lambda resp: http_errors.append(f"{resp.status} {resp.url}")
            if resp.status >= 400
            else None,
        )

        page.goto(f"{base_url}/cockpit.html", wait_until="networkidle")
        page.keyboard.press("Escape")

        # 1. Trigger discovery run -> unconditional 1-click reviewer demo login flow
        page.locator("#runBtn").click()
        demo_btn = page.locator('[data-action="demo-login"]').first
        demo_btn.wait_for(state="visible", timeout=5000)
        demo_btn.click()
        page.locator("#authModal[open]").wait_for(state="detached", timeout=5000)
        page.locator("#runBtn[data-action='run-discovery']").wait_for(state="visible", timeout=5000)
        page.locator("#runBtn").click()

        page.locator("#leadsContainer .lead-card").first.wait_for(state="visible", timeout=25000)

        # Verify runId was recorded in browser state
        run_id = page.evaluate("() => window.state?.runId || window.activeRunResult?.runId || ''")
        assert run_id, "Expected live discovery run to populate runId"

        # 2. Verify POST ./api/molecule/svg renders as blob: <img> with zero CSP errors (in Chem Lab tab)
        page.locator("#studioTabChemlab").click()
        page.locator("#workbenchSmilesInput").fill("CC(=O)Nc1ccc(O)cc1")
        page.locator("#workbenchSmilesInput").dispatch_event("input")
        page.wait_for_function(
            """() => {
                const img = document.getElementById('wb2dPreviewImg');
                return img && !img.classList.contains('hidden') && (img.src || '').startsWith('blob:');
            }""",
            timeout=10000,
        )

        # 3. Verify POST ./api/redock + delta + Revert
        page.locator('[data-action="trigger-redock"]').click()
        page.wait_for_function(
            """() => {
                const el = document.getElementById('redockAffinityDisplay');
                return el && el.textContent && el.textContent.trim().length > 0;
            }""",
            timeout=10000,
        )
        revert_btn = page.locator('[data-action="revert-lead"]')
        if revert_btn.count() > 0 and revert_btn.first.is_visible():
            revert_btn.first.click()

        # 4. Verify GET /api/dossier?run_id=... returns X-Dossier-Source: live-run
        dossier_check = page.evaluate(
            """async (rid) => {
                const res = await fetch(`./api/dossier?run_id=${encodeURIComponent(rid)}`);
                return {
                    status: res.status,
                    source: res.headers.get('X-Dossier-Source'),
                    text: await res.text()
                };
            }""",
            run_id,
        )
        assert dossier_check["status"] == 200
        assert dossier_check["source"] == "live-run"
        assert "BioNeMo" in dossier_check["text"] or "#" in dossier_check["text"]

        # 5. Verify POST /api/dossier/pdf returns %PDF- bytes
        pdf_magic = page.evaluate(
            """async (rid) => {
                const res = await fetch('./api/dossier/pdf', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-BioNeMo-CSRF': '1' },
                    body: JSON.stringify({
                        run_id: rid,
                        target: 'KRAS G12D',
                        pdb_id: '7RPZ',
                        provenance: 'Measured / Live Backend',
                        leads: window.state?.currentLeads || []
                    })
                });
                const buf = new Uint8Array(await res.arrayBuffer());
                const header = String.fromCharCode(...buf.slice(0, 5));
                return { status: res.status, header, size: buf.length };
            }""",
            run_id,
        )
        assert pdf_magic["status"] == 200
        assert pdf_magic["header"] == "%PDF-"
        assert pdf_magic["size"] > 100

        assert console_errors == [], f"Console/CSP errors: {console_errors}"
        assert http_errors == [], f"Unexpected HTTP >=400 responses: {http_errors}"
    finally:
        context.close()
        proc.terminate()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate(timeout=5)
