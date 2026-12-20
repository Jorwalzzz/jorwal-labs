"""
Phase 6B Behavioral Hardening & Negative-Case Regression Suite.

Covers:
1. `.assetsignore` + `_site/` staging allowlist & forbidden-file detection.
2. `audit_release.py` negative cases (root-relative paths, hardcoded counts, stale versions, dead `web/`).
3. `routes_owner` loopback, anti-forwarding, boot-token, and auth fail-closed checks.
4. Multi-threaded concurrency safety for `TrialLimiter` and `AuthManager` atomic quota accounting.
5. RDKit cheminformatics edge cases (empty, invalid, salted, oversized SMILES).
6. MCP error paths (`SecretScrubber` redaction, path traversal, restricted data files, oversize caps).
7. Wheel CLI & shim `--help` smoke verification (`jorwal`, `bionemo-benchmark`, `bionemo-mcp`).
"""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from bionemo_benchmark.agents.admet_critic import ADMETCriticAgent
from bionemo_benchmark.core.models import MoleculeCandidate
from bionemo_benchmark.core.pipeline import BenchmarkPipeline
from bionemo_benchmark.infra.auth_manager import AuthManager
from bionemo_benchmark.infra.owner_security import OWNER_TOKEN_HEADER, owner_security_manager
from bionemo_benchmark.infra.security_sentinel import SafeSanitizer
from bionemo_benchmark.infra.trial_limiter import TrialLimiter
from bionemo_benchmark.mcp import server as mcp_server
from bionemo_benchmark.server.app import app

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "audit"))
import audit_release  # noqa: E402
import stage_public_site  # noqa: E402


class TestStagingAllowlistAndAssetsIgnore:
    """Verify `.assetsignore` and `scripts/stage_public_site.py` exclude secrets and fail on leaks."""

    def test_assetsignore_blocks_sensitive_patterns(self) -> None:
        patterns = {
            line.strip()
            for line in (REPO_ROOT / ".assetsignore").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }
        expected_excludes = {
            ".env",
            ".auth_secret",
            ".trial_secret",
            ".owner_boot_token",
            "data/.*",
            "data/*_auth.json",
            "data/*_ledger.json",
            "data/*.db*",
            "data/feedback_submissions.json",
            "data/owner_auth.json",
            "results/*.csv",
            "results/runs/",
            "src",
            "tests",
        }
        missing = expected_excludes - patterns
        assert not missing, f".assetsignore missing critical exclusions: {sorted(missing)}"

    def test_stage_public_site_excludes_secrets_and_rejects_injected_forbidden_files(
        self, tmp_path: Path
    ) -> None:
        site_dir = tmp_path / "_site"
        rc = stage_public_site.stage_public_site(repo_root=REPO_ROOT, site_dir=site_dir)
        assert rc == 0
        assert (site_dir / ".nojekyll").is_file()
        assert (site_dir / "index.html").is_file()
        assert (site_dir / "bionemo" / "index.html").is_file()
        assert (site_dir / "bionemo" / "cockpit.html").is_file()
        assert (site_dir / "bionemo" / "results" / "benchmark_summary.json").is_file()

        # Secrets and private artifacts must never be staged
        forbidden_rel = (
            "bionemo/.env",
            "bionemo/data/.auth_secret",
            "bionemo/data/.trial_secret",
            "bionemo/data/users_auth.json",
            "bionemo/data/trial_ledger.json",
            "bionemo/data/feedback_submissions.json",
            "bionemo/results/benchmark_summary.csv",
            "bionemo/src",
            "bionemo/tests",
        )
        for rel in forbidden_rel:
            assert not (site_dir / rel).exists(), f"Forbidden path was staged: {rel}"

        assert stage_public_site.verify_staged_site(site_dir) == []

        # Injecting any forbidden artifact must cause verify_staged_site to fail non-empty
        injected_env = site_dir / "bionemo" / ".env"
        injected_env.write_text("NVIDIA_API_KEY=nvapi-secret\n", encoding="utf-8")
        violations_env = stage_public_site.verify_staged_site(site_dir)
        assert violations_env, "Injected .env must be flagged by verify_staged_site"
        injected_env.unlink()

        injected_ledger = site_dir / "bionemo" / "data" / "users_auth.json"
        injected_ledger.write_text("{}", encoding="utf-8")
        violations_ledger = stage_public_site.verify_staged_site(site_dir)
        assert violations_ledger, "Injected users_auth.json must be flagged by verify_staged_site"
        injected_ledger.unlink()

        injected_csv = site_dir / "bionemo" / "results" / "benchmark_summary.csv"
        injected_csv.write_text("col\n1\n", encoding="utf-8")
        violations_csv = stage_public_site.verify_staged_site(site_dir)
        assert violations_csv, "Injected benchmark_summary.csv must be flagged by verify_staged_site"


class TestAuditReleaseNegativeCases:
    """Negative-fixture tests proving `audit_release.py` catches regressions."""

    def test_audit_detects_root_relative_paths(self, tmp_path: Path) -> None:
        html_file = tmp_path / "index.html"
        html_file.write_text(
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<link rel="stylesheet" href="/css/base.css">'
            "</head><body>"
            '<img src="/assets/img/logo.png" alt="Logo">'
            "</body></html>",
            encoding="utf-8",
        )
        state = audit_release.validate_html_file(html_file, tmp_path)
        path_errors = [i for i in state.issues if i.severity == "ERROR" and i.category == "PATH"]
        assert len(path_errors) >= 2
        assert any("/css/base.css" in i.message for i in path_errors)
        assert any("/assets/img/logo.png" in i.message for i in path_errors)

    def test_audit_detects_inconsistent_test_counts_and_stale_v25_and_dead_web(
        self, tmp_path: Path
    ) -> None:
        audit_root = tmp_path / "audit_neg"
        (audit_root / "results").mkdir(parents=True, exist_ok=True)
        (audit_root / "pyproject.toml").write_text(
            '[project]\nversion = "2.3.0"\n', encoding="utf-8"
        )
        (audit_root / "results" / "benchmark_summary.json").write_text(
            '{"benchmark_metadata": {"version": "2.3.0"}, "benchmarks": []}',
            encoding="utf-8",
        )
        (audit_root / "README.md").write_text(
            "# Docs\n257/257 HERMETIC TESTS\nSee `web/cockpit.html`.\n",
            encoding="utf-8",
        )
        idx_html = audit_root / "index.html"
        idx_html.write_text(
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"></head>'
            "<body><p>SUITE v2.5</p><p>126/126 HERMETIC TESTS</p></body></html>",
            encoding="utf-8",
        )
        ckp_html = audit_root / "cockpit.html"
        ckp_html.write_text(
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"></head>'
            "<body><p>126/126 HERMETIC TESTS</p></body></html>",
            encoding="utf-8",
        )

        idx_state = audit_release.validate_html_file(idx_html, audit_root)
        ckp_state = audit_release.validate_html_file(ckp_html, audit_root)
        issues = audit_release.audit_repo_parity(
            audit_root,
            audit_root / "results" / "benchmark_summary.json",
            idx_state,
            ckp_state,
        )
        msgs = [i.message for i in issues]
        assert any("Disallowed" in m for m in msgs)
        assert any("v2.5" in m for m in msgs)
        assert any("Dead `web/` path reference" in m for m in msgs)

    def test_public_entrypoints_include_mandatory_nvidia_disclaimer(self) -> None:
        for rel in ("index.html", "cockpit.html", "README.md"):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            assert (
                "not sponsored, endorsed, certified, or affiliated with NVIDIA Corporation" in text
            ), f"{rel} missing mandatory NVIDIA Trademark & Non-Affiliation Notice"


class TestRoutesOwnerFailClosed:
    """Verify `routes_owner` enforces loopback, rejects forwarding headers, and fails closed."""

    def test_owner_routes_reject_non_loopback_and_forwarding_headers(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("BIONEMO_OWNER_AUTH_PATH", str(tmp_path / "missing_owner.json"))
        owner_security_manager.rotate_boot_token()

        # Non-loopback caller rejected on status, login, logout, feedback
        remote_client = TestClient(app, client=("198.51.100.25", 50000))
        st_remote = remote_client.get("/api/owner/status")
        assert st_remote.status_code == 403
        assert st_remote.json()["error"] == "LOOPBACK_REQUIRED"

        lo_remote = remote_client.post(
            "/api/owner/logout",
            headers={"X-BioNeMo-CSRF": "1"},
        )
        assert lo_remote.status_code == 403
        assert lo_remote.json()["error"] == "LOOPBACK_REQUIRED"

        fb_remote = remote_client.get("/api/owner/feedback")
        assert fb_remote.status_code == 403
        assert fb_remote.json()["error"] == "OWNER_REQUIRED"

        # Loopback caller with X-Forwarded-For or CF-Connecting-IP rejected
        local_client = TestClient(app, client=("127.0.0.1", 50001))
        for hdr_name, hdr_val in (
            ("X-Forwarded-For", "127.0.0.1"),
            ("CF-Connecting-IP", "203.0.113.5"),
            ("Forwarded", "for=127.0.0.1"),
        ):
            st_fwd = local_client.get("/api/owner/status", headers={hdr_name: hdr_val})
            assert st_fwd.status_code == 403
            assert st_fwd.json()["error"] == "FORWARDED_OWNER_REJECTED"

            lo_fwd = local_client.post(
                "/api/owner/logout",
                headers={"X-BioNeMo-CSRF": "1", hdr_name: hdr_val},
            )
            assert lo_fwd.status_code == 403
            assert lo_fwd.json()["error"] == "FORWARDED_OWNER_REJECTED"

        # Login without valid boot token fails closed
        login_res = local_client.post(
            "/api/owner/login",
            headers={OWNER_TOKEN_HEADER: "invalid-boot-token"},
            json={"owner_id": "owner", "password": "wrong-password"},
        )
        assert login_res.status_code in (401, 403, 503)


class TestConcurrencyQuotaSafety:
    """Multi-threaded reservation, commit, and refund safety for TrialLimiter & AuthManager."""

    def test_trial_limiter_concurrent_reservations_never_exceed_limit(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("DISABLE_TRIAL_LIMIT", "false")
        limiter = TrialLimiter(
            ledger_path=str(tmp_path / "concurrent_trial.json"),
            max_runs=3,
            max_subnet_runs=20,
            max_global_daily_runs=50,
        )
        fp = limiter.compute_composite_fingerprint("fp-conc", "Mozilla/5.0", "en-US")

        def _attempt(_idx: int) -> bool:
            allowed, _ = limiter.consume_trial_run("sess-concurrent-1", fp, "198.51.100.77")
            return allowed

        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(_attempt, range(10)))

        assert outcomes.count(True) == 3
        assert outcomes.count(False) == 7
        usage = limiter.check_usage("sess-concurrent-1", fp, "198.51.100.77")
        assert usage["runs_used"] == 3
        assert usage["runs_remaining"] == 0

    def test_auth_manager_concurrent_consume_and_refund_atomicity(self, tmp_path: Path) -> None:
        mgr = AuthManager(
            ledger_path=str(tmp_path / "concurrent_auth.json"),
            feedback_path=str(tmp_path / "concurrent_fb.json"),
            daily_limit=5,
            iterations=1000,
        )
        ok, user, err = mgr.register_user("parallel@stanford.edu", "ParallelPass123!")
        assert ok, err
        uid = user["user_id"]

        def _consume(_idx: int):
            return mgr.consume_run(uid)

        with ThreadPoolExecutor(max_workers=8) as pool:
            decisions = list(pool.map(_consume, range(12)))

        allowed_ids = [d.reservation_id for d in decisions if d.allowed]
        denied = [d for d in decisions if not d.allowed]
        assert len(allowed_ids) == 5
        assert len(denied) == 7
        assert mgr.get_user_quota(uid)["runs_remaining"] == 0

        # Commit 3 and refund 2 concurrently
        def _settle(idx_res: tuple[int, str | None]) -> None:
            idx, res_id = idx_res
            assert res_id is not None
            if idx < 2:
                mgr.refund_run(res_id)
            else:
                mgr.commit_run(res_id)

        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(_settle, enumerate(allowed_ids)))

        assert mgr.get_user_quota(uid)["runs_remaining"] == 2
        assert mgr.consume_run(uid).allowed is True
        assert mgr.consume_run(uid).allowed is True
        assert mgr.consume_run(uid).allowed is False


class TestRDKitEdgeCasesAndMCPErrorPaths:
    """Edge-case coverage for RDKit sanitization/ADMET and MCP error scrubbing/path guards."""

    @pytest.mark.parametrize(
        "bad_smiles",
        ["", "   ", "C1(C", "INVALID_CHEM_XYZ", "C" * 2050],
    )
    def test_rdkit_rejects_empty_invalid_and_oversized_smiles(self, bad_smiles: str) -> None:
        res = BenchmarkPipeline.sanitize_ligand_smiles(bad_smiles)
        assert res.is_valid is False
        assert not res.canonical_smiles
        assert res.error_message

        with pytest.raises(ValueError):
            SafeSanitizer.sanitize_chemical_smiles(bad_smiles, max_length=2048)

    def test_rdkit_desalts_multifragment_smiles_and_handles_invalid_admet(self) -> None:
        salted = BenchmarkPipeline.sanitize_ligand_smiles("CC(=O)Nc1ccc(O)cc1.[Na+]")
        assert salted.is_valid is True
        assert "[Na+]" in (salted.canonical_smiles or "")

        medchem_salted = mcp_server.bionemo_screen_medchem("CC(=O)Nc1ccc(O)cc1.[Na+]")
        assert medchem_salted["valid"] is True
        assert medchem_salted["is_salt_desalted"] is True

        critic = ADMETCriticAgent()
        evaluated, _ = critic.evaluate_candidates(
            [
                MoleculeCandidate(
                    id="SALT-01",
                    smiles="CC(=O)Nc1ccc(O)cc1.[Na+]",
                    parent_smiles="CC(=O)Nc1ccc(O)cc1.[Na+]",
                ),
                MoleculeCandidate(
                    id="BAD-01",
                    smiles="not-a-valid-smiles",
                    parent_smiles="not-a-valid-smiles",
                ),
            ]
        )
        assert evaluated[0].is_salt_desalted is True
        assert "[Na+]" not in evaluated[0].smiles
        assert evaluated[1].admet_verdict == "REJECT"

    def test_mcp_error_paths_scrub_secrets_and_block_traversal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from bionemo_benchmark.core.client import NimBioClient

        fake_key = "nvapi-" + "SecretKey9876543210abcdef"

        class _BoomClient(NimBioClient):
            def __init__(self, mock: bool = True) -> None:
                super().__init__(mock=mock)

            def get_esm2_embeddings(self, seq: str) -> None:
                raise RuntimeError(f"Upstream failure with Authorization: Bearer {fake_key}")

            def dock_complex(self, **kwargs: object) -> None:
                raise RuntimeError(f"Docking failure for api_key={fake_key}")

        monkeypatch.setattr(mcp_server, "NimBioClient", _BoomClient)

        esm_err = mcp_server.bionemo_query_esm2_embedding("MTEYKLVVVGAGGVG", mock=True)
        assert esm_err["valid"] is False
        assert fake_key not in esm_err["error"]
        assert "[REDACTED_SECRET]" in esm_err["error"]

        dock_err = mcp_server.bionemo_query_diffdock("MTEYKLVVVGAGGVG", "CCO", mock=True)
        assert "error" in dock_err
        assert fake_key not in dock_err["error"]
        assert "[REDACTED_SECRET]" in dock_err["error"]

        # Benchmark path restrictions
        for bad_path in (
            "../pyproject.toml",
            "data/users_auth.json",
            "data/.auth_secret",
            "data/screened_candidates_summary.csv",
        ):
            res = mcp_server.bionemo_run_benchmark(mock=True, complexes_path=bad_path)
            assert "error" in res

        # Validate pose edge cases
        assert mcp_server.bionemo_validate_pose("")["valid"] is False
        assert mcp_server.bionemo_validate_pose("x" * 1_100_000)["valid"] is False
        assert (
            mcp_server.bionemo_validate_pose(
                "MOCK\nM  END\n", pdb_text="HEADER    RICIN A-CHAIN TOXIN\n"
            )["valid"]
            is False
        )

        # Fetch RCSB HTTP 404 & oversize error paths
        mock_resp = MagicMock()
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = False
        mock_resp.status_code = 404
        monkeypatch.setattr(mcp_server.requests, "request", lambda *a, **kw: mock_resp)
        fetch_404 = mcp_server.bionemo_fetch_rcsb_pdb("7RPZ")
        assert fetch_404["valid"] is False
        assert "404" in fetch_404["error"]

        mock_big = MagicMock()
        mock_big.__enter__.return_value = mock_big
        mock_big.__exit__.return_value = False
        mock_big.status_code = 200
        mock_big.headers = {"Content-Length": str(10_000_000)}
        monkeypatch.setattr(mcp_server.requests, "request", lambda *a, **kw: mock_big)
        fetch_big = mcp_server.bionemo_fetch_rcsb_pdb("7RPZ")
        assert fetch_big["valid"] is False
        assert "5 MB" in fetch_big["error"]


class TestCLIHelpSmokeChecks:
    """Verify CLI entrypoints and root shims respond cleanly to `--help` with exit code 0."""

    def test_cli_entrypoints_help_exit_zero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from bionemo_benchmark.cli import benchmark as cli_benchmark
        from bionemo_benchmark.cli import serve as cli_serve

        with pytest.raises(SystemExit) as exc_serve:
            cli_serve.main(["--help"])
        assert exc_serve.value.code == 0

        with pytest.raises(SystemExit) as exc_mcp:
            mcp_server.main(["--help"])
        assert exc_mcp.value.code == 0

        monkeypatch.setattr(sys, "argv", ["bionemo-benchmark", "--help"])
        with pytest.raises(SystemExit) as exc_bench:
            cli_benchmark.main()
        assert exc_bench.value.code == 0

    def test_root_cli_shims_help_subprocess(self) -> None:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        for script in ("serve_cockpit.py", "run_benchmark.py"):
            proc = subprocess.run(
                [sys.executable, str(REPO_ROOT / script), "--help"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            assert proc.returncode == 0, f"{script} --help failed: {proc.stderr}"
