"""
Deterministic unit and integration tests for FastAPI Server Endpoints,
Input Validation, Path Traversal Defenses, Rate Limiting, and Authentication.
Part of NVIDIA BioNeMo Benchmark Suite.
Copyright (C) 2026 Jorwalzzz.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from bionemo_benchmark.server.app import app


@pytest.fixture
def client():
    return TestClient(app)


class TestServerStaticAndSecurityHeaders:
    """Verifies enterprise security headers, path traversal protection, and root asset whitelisting."""

    def test_security_headers_present_on_root_assets(self, client):
        res = client.get("/cockpit.css")
        assert res.status_code == 200
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] in ("DENY", "SAMEORIGIN")
        assert "x-xss-protection" not in res.headers
        assert "default-src 'self'" in res.headers["content-security-policy"]

    def test_non_whitelisted_root_file_blocked(self, client):
        assert client.get("/pyproject.toml").status_code == 404
        assert client.get("/.env").status_code == 404
        assert client.get("/README.md").status_code == 404

    def test_path_traversal_attack_blocked(self, client):
        bad_paths = [
            "/..%2F..%2Fpyproject.toml",
            "/..\\..\\pyproject.toml",
            "/assets/../../.env",
            "/data/../../pyproject.toml",
        ]
        for p in bad_paths:
            res = client.get(p)
            assert res.status_code in (400, 404)

    def test_oversized_payload_rejected(self, client):
        huge_payload = {"smiles": "C" * 150000}
        res = client.post("/api/redock", json=huge_payload)
        assert res.status_code == 413
        assert res.json()["error"] == "PAYLOAD_TOO_LARGE"


class TestTargetAndBenchmarkEndpoints:
    """Verifies health probes, target resolution, and API defense mechanisms."""

    def test_health_endpoints(self, client):
        res_h = client.get("/api/health")
        assert res_h.status_code == 200
        assert res_h.json()["status"] == "healthy"

        res_hz = client.get("/healthz")
        assert res_hz.status_code == 200
        assert res_hz.json()["status"] == "healthy"

    def test_fetch_target_valid_and_validation_guard(self, client):
        res_valid = client.post("/api/target/fetch", json={"target": "8AZV"})
        assert res_valid.status_code == 200
        assert res_valid.json()["pdb_id"] == "8AZV"

        # Biosecurity restriction triggers 400 VALIDATION_FAILED on regulated toxin
        res_bad = client.post("/api/target/fetch", json={"target": "ricin toxin"})
        assert res_bad.status_code == 400
        assert res_bad.json()["error"] == "VALIDATION_FAILED"

    def test_redock_malformed_json_rejected(self, client, monkeypatch):
        monkeypatch.setenv("DISABLE_TRIAL_LIMIT", "true")
        # Non-JSON or malformed syntax returns 400
        res = client.post("/api/redock", content=b"invalid-binary-content-not-json", headers={"Content-Type": "application/json"})
        assert res.status_code == 400

    def test_csrf_origin_rejection(self, client):
        # Requests with untrusted Origin header must be rejected
        res = client.post(
            "/api/resistance/evolve",
            json={"smiles": "CC", "target": "8AZV"},
            headers={"Origin": "https://malicious-phishing-site.com"}
        )
        assert res.status_code == 403
        assert res.json()["error"] == "CSRF_ORIGIN_REJECTED"


class TestAuthAndQuotaEndpoints:
    """Verifies session lifecycle, trial status checks, and registration paths."""

    def test_trial_status_endpoint(self, client):
        res = client.get("/api/trial-status")
        assert res.status_code == 200
        data = res.json()
        assert "runs_remaining" in data
        assert data["runs_remaining"] >= 0

    def test_unauthenticated_me_endpoint(self, client):
        res = client.get("/api/auth/me")
        assert res.status_code == 200
        data = res.json()
        assert data["authenticated"] is False
        assert "quota" in data

    def test_register_and_login_flow(self, client):
        test_email = "scientist_hermetic_unit_test@stanford.edu"
        reg_payload = {
            "email": test_email,
            "password": "StrongPassword123!",
            "full_name": "Hermetic Scientist",
            "organization": "Stanford BioE",
        }
        reg_res = client.post(
            "/api/auth/register",
            json=reg_payload,
            headers={"X-BioNeMo-CSRF": "1"},
        )
        assert reg_res.status_code == 200, f"Registration failed: {reg_res.text}"
        reg_body = reg_res.json()
        assert reg_body["success"] is True
        assert "token" not in reg_body
        assert "bionemo_auth_token" in reg_res.cookies

        # Duplicate registration must be rejected with 400
        dup_res = client.post(
            "/api/auth/register",
            json=reg_payload,
            headers={"X-BioNeMo-CSRF": "1"},
        )
        assert dup_res.status_code == 400

        # Valid login must succeed and issue HttpOnly auth cookie
        login_res = client.post(
            "/api/auth/login",
            json={"email": test_email, "password": "StrongPassword123!"},
            headers={"X-BioNeMo-CSRF": "1"},
        )
        assert login_res.status_code == 200
        assert login_res.json()["success"] is True
        assert "bionemo_auth_token" in login_res.cookies

        # Wrong password must fail closed with 401
        bad_login = client.post(
            "/api/auth/login",
            json={"email": test_email, "password": "WrongPassword999!"},
            headers={"X-BioNeMo-CSRF": "1"},
        )
        assert bad_login.status_code == 401


class TestPhase0HardeningAndAllowlists:
    """Verifies fail-closed defaults, TrustedHost, HSTS, CORS on ASGI errors, and allowlisted routes."""

    def test_version_and_fail_closed_default(self, client, monkeypatch):
        assert app.version == "2.3.0"
        monkeypatch.delenv("DISABLE_TRIAL_LIMIT", raising=False)
        res = client.post("/api/redock", json={"smiles": "CC", "target": "KRAS"})
        assert res.status_code == 401
        assert res.json()["error"] == "AUTHENTICATION_REQUIRED"

    def test_trusted_host_rejects_untrusted_host(self, client):
        res = client.get("/api/health", headers={"Host": "evil.attacker.example"})
        assert res.status_code == 400

    def test_hsts_emitted_only_over_trusted_https(self, client):
        http_res = client.get("/api/health")
        assert http_res.status_code == 200
        assert "strict-transport-security" not in http_res.headers

        https_res = client.get("/api/health", headers={"X-Forwarded-Proto": "https"})
        assert https_res.status_code == 200
        assert https_res.headers.get("strict-transport-security") == "max-age=31536000; includeSubDomains"

    def test_negative_content_length_and_cors_on_asgi_errors(self, client):
        res = client.post(
            "/api/target/fetch",
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                "Content-Length": "-5",
                "Origin": "http://127.0.0.1:8000",
            },
        )
        assert res.status_code == 400
        assert res.json()["error"] == "INVALID_CONTENT_LENGTH"
        assert res.headers.get("access-control-allow-origin") == "http://127.0.0.1:8000"
        assert res.headers.get("access-control-allow-credentials") == "true"

    def test_allowlisted_data_and_results_routes(self, client):
        from pathlib import Path

        from bionemo_benchmark.server import serializers

        data_dir = Path(serializers.DATA_DIR)
        pdbs_dir = data_dir / "pdbs"
        results_dir = Path(serializers.RESULTS_DIR)
        pdbs_dir.mkdir(parents=True, exist_ok=True)
        results_dir.mkdir(parents=True, exist_ok=True)

        (data_dir / "sample_complexes.json").write_text("[]", encoding="utf-8")
        (data_dir / "screened_candidates_summary.csv").write_text("id\n1\n", encoding="utf-8")
        (pdbs_dir / "7RPZ.pdb").write_text("HEADER    TEST\nEND\n", encoding="utf-8")
        (results_dir / "benchmark_summary.json").write_text("{}", encoding="utf-8")

        assert client.get("/data/sample_complexes.json").status_code == 200
        assert client.get("/data/screened_candidates_summary.csv").status_code == 200
        assert client.get("/data/pdbs/7RPZ.pdb").status_code == 200
        assert client.get("/data/pdbs/7RPZ").status_code == 200
        assert client.get("/data/pdbs/INVALID_ID").status_code == 400
        assert client.get("/results/benchmark_summary.json").status_code == 200
        assert client.get("/results/runs/secret.json").status_code == 404
        assert client.get("/results/.env").status_code == 404

    def test_free_port_skips_bound_socket_and_local_flag(self, monkeypatch):
        import os
        import socket
        import sys

        import uvicorn

        app_mod = sys.modules["bionemo_benchmark.server.app"]

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as bound:
            bound.bind(("127.0.0.1", 0))
            busy_port = bound.getsockname()[1]
            chosen = app_mod._free_port("127.0.0.1", busy_port, tries=10)
            assert chosen != busy_port

        captured: dict[str, object] = {}

        def _fake_run(asgi_app, host="127.0.0.1", port=8000, reload=False):
            captured["host"] = host
            captured["port"] = port

        monkeypatch.setattr(uvicorn, "run", _fake_run)
        monkeypatch.delenv("PORT", raising=False)
        monkeypatch.setenv("DISABLE_TRIAL_LIMIT", "false")
        app_mod.main(["--host", "127.0.0.1", "--port", "0", "--local"])
        assert os.environ.get("DISABLE_TRIAL_LIMIT") == "true"
        assert captured["host"] == "127.0.0.1"
