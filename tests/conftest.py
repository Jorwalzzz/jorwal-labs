"""Pytest configuration ensuring hermetic test isolation and shared browser fixtures."""

from __future__ import annotations

import atexit
import functools
import http.server
import os
import shutil
import socketserver
import tempfile
import threading
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
_SESSION_ISOLATION_DIR = Path(tempfile.mkdtemp(prefix="bionemo_pytest_session_"))


def _cleanup_session_isolation_dir() -> None:
    """Remove session-level temporary ledger directory reliably."""
    shutil.rmtree(_SESSION_ISOLATION_DIR, ignore_errors=True)


atexit.register(_cleanup_session_isolation_dir)


def _init_session_isolation_env() -> None:
    """Point import-time ledgers and secrets to a temporary directory before test collection."""
    data_dir = _SESSION_ISOLATION_DIR / "data"
    results_dir = _SESSION_ISOLATION_DIR / "results"
    data_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)

    os.environ.setdefault("AUTH_LEDGER_PATH", str(data_dir / "users_auth.json"))
    os.environ.setdefault("FEEDBACK_LEDGER_PATH", str(data_dir / "feedback_submissions.json"))
    os.environ.setdefault("TRIAL_LEDGER_PATH", str(data_dir / "trial_ledger.json"))
    os.environ.setdefault("BIONEMO_OWNER_AUTH_PATH", str(data_dir / "owner_auth.json"))
    os.environ.setdefault("BIONEMO_OWNER_BOOT_TOKEN_PATH", str(data_dir / "owner_boot_token"))
    os.environ.setdefault("AUTH_SECRET_KEY", "pytest-hermetic-auth-secret-key-0123456789abcdef")
    os.environ.setdefault("TRIAL_SECRET_KEY", "pytest-hermetic-trial-secret-key-0123456789abcdef")
    os.environ.setdefault("DEMO_EVALUATOR_PASSWORD", "pytest-hermetic-demo-evaluator-2026")


_init_session_isolation_env()


def pytest_configure(config: pytest.Config) -> None:
    """Register custom markers cleanly."""
    config.addinivalue_line(
        "markers",
        "browser: mark test as requiring a headless Chromium browser via Playwright",
    )


def pytest_unconfigure(config: pytest.Config) -> None:
    """Remove session-level temporary ledger directory after pytest completes."""
    _cleanup_session_isolation_dir()


def _redirect_repo_subpath(raw_path: str | Path, repo_subpath: Path, tmp_target: Path) -> str:
    """Redirect any path resolving inside a tracked repository directory into `tmp_target`."""
    resolved = Path(raw_path).resolve()
    target_root = repo_subpath.resolve()
    if resolved == target_root or resolved.is_relative_to(target_root):
        rel = resolved.relative_to(target_root)
        redirected = tmp_target / rel
        redirected.mkdir(parents=True, exist_ok=True)
        return str(redirected)
    return str(raw_path)


@pytest.fixture(autouse=True)
def isolate_workspace_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Redirect all filesystem writes targeting `results/` and `data/` into `tmp_path`."""
    import bionemo_benchmark.agents.orchestrator as orchestrator_mod
    import bionemo_benchmark.core.metrics as metrics_mod
    import bionemo_benchmark.domain.pdb_utils as pdb_utils_mod
    import bionemo_benchmark.infra.auth_manager as auth_manager_mod
    import bionemo_benchmark.infra.bot_guard as bot_guard_mod
    import bionemo_benchmark.infra.trial_limiter as trial_limiter_mod
    import bionemo_benchmark.server.routes_auth as routes_auth_mod
    import bionemo_benchmark.server.routes_campaign as routes_campaign_mod
    import bionemo_benchmark.server.routes_owner as routes_owner_mod
    import bionemo_benchmark.server.routes_structure as routes_structure_mod
    import bionemo_benchmark.server.serializers as serializers_mod

    tmp_results = tmp_path / "results"
    tmp_data = tmp_path / "data"
    tmp_pdbs = tmp_data / "pdbs"
    tmp_results.mkdir(parents=True, exist_ok=True)
    tmp_pdbs.mkdir(parents=True, exist_ok=True)

    auth_ledger = str(tmp_data / "users_auth.json")
    feedback_ledger = str(tmp_data / "feedback_submissions.json")
    trial_ledger = str(tmp_data / "trial_ledger.json")
    trial_secret = str(tmp_data / ".trial_secret")
    owner_auth = str(tmp_data / "owner_auth.json")
    owner_boot_token = str(tmp_data / "owner_boot_token")

    monkeypatch.setenv("AUTH_LEDGER_PATH", auth_ledger)
    monkeypatch.setenv("FEEDBACK_LEDGER_PATH", feedback_ledger)
    monkeypatch.setenv("TRIAL_LEDGER_PATH", trial_ledger)
    monkeypatch.setenv("BIONEMO_OWNER_AUTH_PATH", owner_auth)
    monkeypatch.setenv("BIONEMO_OWNER_BOOT_TOKEN_PATH", owner_boot_token)
    monkeypatch.setenv("AUTH_SECRET_KEY", "pytest-hermetic-auth-secret-key-0123456789abcdef")
    monkeypatch.setenv("TRIAL_SECRET_KEY", "pytest-hermetic-trial-secret-key-0123456789abcdef")
    monkeypatch.setenv(
        "DEMO_EVALUATOR_PASSWORD",
        os.environ.get("DEMO_EVALUATOR_PASSWORD", "pytest-hermetic-demo-evaluator-2026"),
    )

    monkeypatch.setattr(auth_manager_mod, "DATA_DIR", str(tmp_data))
    monkeypatch.setattr(auth_manager_mod, "AUTH_LEDGER_PATH", auth_ledger)
    monkeypatch.setattr(auth_manager_mod, "FEEDBACK_LEDGER_PATH", feedback_ledger)

    monkeypatch.setattr(trial_limiter_mod, "DATA_DIR", str(tmp_data))
    monkeypatch.setattr(trial_limiter_mod, "LEDGER_PATH", trial_ledger)
    monkeypatch.setattr(trial_limiter_mod, "SECRET_KEY_PATH", trial_secret)

    monkeypatch.setattr(serializers_mod, "DATA_DIR", str(tmp_data))
    monkeypatch.setattr(serializers_mod, "RESULTS_DIR", str(tmp_results))
    monkeypatch.setattr(serializers_mod, "ASSETS_DIR", str(tmp_results / "assets"))
    monkeypatch.setattr(routes_campaign_mod, "RESULTS_DIR", str(tmp_results))

    with serializers_mod.in_flight_limiter._lock:
        serializers_mod.in_flight_limiter._buckets.clear()
    bot_guard_mod.rate_limiter.reset()

    fresh_auth = auth_manager_mod.AuthManager(
        ledger_path=auth_ledger,
        feedback_path=feedback_ledger,
    )
    fresh_limiter = trial_limiter_mod.TrialLimiter(ledger_path=trial_ledger)

    monkeypatch.setattr(serializers_mod, "auth_manager", fresh_auth)
    monkeypatch.setattr(routes_auth_mod, "auth_manager", fresh_auth)
    monkeypatch.setattr(routes_campaign_mod, "auth_manager", fresh_auth)
    monkeypatch.setattr(routes_owner_mod, "auth_manager", fresh_auth)
    monkeypatch.setattr(routes_structure_mod, "auth_manager", fresh_auth)

    monkeypatch.setattr(serializers_mod, "trial_limiter", fresh_limiter)
    monkeypatch.setattr(routes_auth_mod, "trial_limiter", fresh_limiter)
    monkeypatch.setattr(routes_campaign_mod, "trial_limiter", fresh_limiter)
    monkeypatch.setattr(routes_structure_mod, "trial_limiter", fresh_limiter)

    orig_run_campaign = orchestrator_mod.AgenticScientistOrchestrator.run_discovery_campaign

    def _isolated_run_campaign(
        self: Any,
        target_query: str = "KRAS G12D",
        num_candidates: int = 12,
        rounds: int = 1,
        enable_feedback_loop: bool = True,
        output_dir: str = "results",
    ) -> Any:
        safe_out = _redirect_repo_subpath(output_dir, REPO_ROOT / "results", tmp_results)
        return orig_run_campaign(
            self,
            target_query=target_query,
            num_candidates=num_candidates,
            rounds=rounds,
            enable_feedback_loop=enable_feedback_loop,
            output_dir=safe_out,
        )

    monkeypatch.setattr(
        orchestrator_mod.AgenticScientistOrchestrator,
        "run_discovery_campaign",
        _isolated_run_campaign,
    )

    orig_reporter_init = metrics_mod.BenchmarkReporter.__init__

    def _isolated_reporter_init(
        self: Any,
        records: list[Any],
        output_dir: str = "results",
    ) -> None:
        safe_out = _redirect_repo_subpath(output_dir, REPO_ROOT / "results", tmp_results)
        orig_reporter_init(self, records, output_dir=safe_out)

    monkeypatch.setattr(metrics_mod.BenchmarkReporter, "__init__", _isolated_reporter_init)

    orig_fetch_pdb = pdb_utils_mod.fetch_rcsb_pdb

    def _isolated_fetch_pdb(
        pdb_id: str,
        cache_dir: str = "data/pdbs",
        timeout: float = 15.0,
    ) -> str:
        safe_cache = _redirect_repo_subpath(cache_dir, REPO_ROOT / "data" / "pdbs", tmp_pdbs)
        return orig_fetch_pdb(pdb_id, cache_dir=safe_cache, timeout=timeout)

    monkeypatch.setattr(pdb_utils_mod, "fetch_rcsb_pdb", _isolated_fetch_pdb)
    yield


@pytest.fixture(scope="session")
def staged_site_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the allowlisted static site into a session temporary directory."""
    from scripts.stage_public_site import stage_public_site

    site_root = tmp_path_factory.mktemp("staged_site")
    rc = stage_public_site(repo_root=REPO_ROOT, site_dir=site_root)
    assert rc == 0, "stage_public_site failed while preparing test static site"
    return site_root / "bionemo"


@pytest.fixture(scope="session")
def static_site_url(staged_site_dir: Path) -> Any:
    """Serve the allowlisted staged static site over loopback for Playwright tests."""

    class _QuietHTTPHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

    class _ThreadedServer(socketserver.ThreadingTCPServer):
        request_queue_size = 128
        daemon_threads = True
        allow_reuse_address = True

    handler = functools.partial(_QuietHTTPHandler, directory=str(staged_site_dir))
    server = _ThreadedServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)


@pytest.fixture(scope="session")
def browser() -> Any:
    """Shared session-scoped headless Chromium browser for `@pytest.mark.browser` tests."""
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    with sync_playwright() as pw:
        launched = pw.chromium.launch(headless=True)
        try:
            yield launched
        finally:
            launched.close()
