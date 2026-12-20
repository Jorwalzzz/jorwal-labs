"""
Stage 1B Security, Proxy IP Extraction, CSRF, ASGI Chunked Limits, SSE Streaming,
SSRF DNS/Redirect Hardening, MCP Sync & XSS Prevention Regression Suite.
"""

from __future__ import annotations

import asyncio
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from bionemo_benchmark.infra.security_sentinel import SafeSanitizer
from bionemo_benchmark.infra.trial_limiter import extract_client_ip
from bionemo_benchmark.server.app import app

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestTrustedProxyIPExtraction:
    """Verify rightmost untrusted-hop X-Forwarded-For extraction."""

    def test_extract_client_ip_ignores_spoofed_leftmost_hop(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "10.0.0.0/8,172.16.0.0/12")
        # Spoofed leftmost 1.2.3.4 must be ignored; rightmost outside proxy CIDRs is 203.0.113.9
        resolved = extract_client_ip("10.1.2.3", "1.2.3.4, 203.0.113.9, 172.16.5.4")
        assert resolved == "203.0.113.9"

    def test_untrusted_peer_ignores_forwarded_headers(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "10.0.0.0/8")
        resolved = extract_client_ip("198.51.100.77", "8.8.8.8, 127.0.0.1")
        assert resolved == "198.51.100.77"


class TestStrictAntiCSRF:
    """Verify Sec-Fetch-Site, explicit CSRF header/JSON requirement, and exact origin matching."""

    def test_blocks_sec_fetch_site_cross_site_even_from_loopback(self):
        client = TestClient(app, client=("127.0.0.1", 55555))
        resp = client.post(
            "/api/target/fetch",
            headers={
                "Origin": "http://localhost:8000",
                "Sec-Fetch-Site": "cross-site",
                "X-BioNeMo-CSRF": "1",
            },
            json={"target": "KRAS G12D"},
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "CSRF_ORIGIN_REJECTED"

    def test_blocks_bodyless_post_without_csrf_header_even_on_loopback(self):
        client = TestClient(app, client=("127.0.0.1", 55555))
        resp = client.post("/api/run?target=KRAS+G12D&candidates=2")
        assert resp.status_code == 403
        assert resp.json()["error"] == "CSRF_ORIGIN_REJECTED"

    def test_blocks_wildcard_hf_space_and_github_subdomains(self):
        client = TestClient(app, client=("127.0.0.1", 55555))
        for origin in ("https://random-user.hf.space", "https://attacker.github.io"):
            resp = client.post(
                "/api/target/fetch",
                headers={"Origin": origin},
                json={"target": "KRAS"},
            )
            assert resp.status_code == 403
            assert resp.json()["error"] == "CSRF_ORIGIN_REJECTED"


class TestPureASGIStreamingAndChunkedCap:
    """Verify chunked body size cap (no Content-Length) and unbuffered incremental SSE."""

    def test_chunked_streaming_payload_over_128kb_rejected_with_413(self):
        async def _run():
            async def chunked_body():
                for _ in range(5):
                    yield b"x" * 40000  # 200 KB total without Content-Length

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as ac:
                return await ac.post(
                    "/api/redock",
                    content=chunked_body(),
                    headers={"Content-Type": "application/json", "X-BioNeMo-CSRF": "1"},
                )

        with ThreadPoolExecutor(max_workers=1) as pool:
            resp = pool.submit(asyncio.run, _run()).result()
        assert resp.status_code == 413
        assert resp.json()["error"] == "PAYLOAD_TOO_LARGE"

    def test_sse_stream_delivers_events_incrementally_and_refunds_on_failure(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("DISABLE_TRIAL_LIMIT", "true")
        async def _stream_ok():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as ac:
                events: list[str] = []
                async with ac.stream(
                    "POST",
                    "/api/stream",
                    json={"target": "KRAS G12D", "candidates": 2},
                    headers={"X-BioNeMo-CSRF": "1"},
                ) as resp:
                    assert resp.status_code == 200
                    assert "text/event-stream" in resp.headers.get("content-type", "")
                    async for line in resp.aiter_lines():
                        if line.startswith("data: "):
                            payload = json.loads(line[6:])
                            events.append(payload.get("event", ""))
                            if payload.get("event") == "campaign_complete":
                                break
                return events

        with ThreadPoolExecutor(max_workers=1) as pool:
            seen_events = pool.submit(asyncio.run, _stream_ok()).result()
        assert seen_events[0] == "stream_ready"
        assert "campaign_complete" in seen_events

        # Also verify upstream failure mid-SSE refunds quota slot cleanly
        import bionemo_benchmark.server.routes_campaign as routes_campaign_mod

        monkeypatch.setenv("DISABLE_TRIAL_LIMIT", "false")
        sync_client = TestClient(app)
        reg = sync_client.post(
            "/api/auth/register",
            json={"email": "sse_refund@stanford.edu", "password": "StrongPassword123!"},
        )
        assert reg.status_code == 200
        assert "token" not in reg.json()
        auth_cookie = reg.cookies.get("bionemo_auth_token")
        assert auth_cookie

        class BrokenStreamOrch:
            def run_discovery_campaign(self, **kwargs):
                raise RuntimeError("Simulated NIM SSE timeout")

        with monkeypatch.context() as ctx:
            ctx.setattr(routes_campaign_mod, "make_orchestrator", lambda **kw: BrokenStreamOrch())

            async def _stream_fail():
                transport = httpx.ASGITransport(app=app)
                async with (
                    httpx.AsyncClient(
                        transport=transport,
                        base_url="http://127.0.0.1:8000",
                        cookies={"bionemo_auth_token": auth_cookie},
                    ) as ac,
                    ac.stream(
                        "POST",
                        "/api/stream",
                        json={"target": "KRAS G12D", "candidates": 2},
                        headers={"X-BioNeMo-CSRF": "1"},
                    ) as resp,
                ):
                    assert resp.status_code == 200
                    return [json.loads(ln[6:]).get("event") async for ln in resp.aiter_lines() if ln.startswith("data: ")]

            with ThreadPoolExecutor(max_workers=1) as pool:
                fail_events = pool.submit(asyncio.run, _stream_fail()).result()
            assert "campaign_error" in fail_events

        me_res = sync_client.get("/api/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["quota"]["runs_remaining"] == 5


class TestSSRFHardeningAndRedirects:
    """Verify DNS IP checks, metadata blocks, NIM_ALLOW_PRIVATE_HOSTS toggle, and allow_redirects=False."""

    def test_dns_rebinding_private_ip_blocked_by_default(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("NIM_ALLOWED_HOSTS", "custom-nim.internal")
        monkeypatch.delenv("NIM_ALLOW_PRIVATE_HOSTS", raising=False)
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.30.40", 443))],
        )
        with pytest.raises(ValueError, match="non-public IP"):
            SafeSanitizer.validate_outbound_url("https://custom-nim.internal/v1/infer")

        monkeypatch.setenv("NIM_ALLOW_PRIVATE_HOSTS", "true")
        assert (
            SafeSanitizer.validate_outbound_url("https://custom-nim.internal/v1/infer")
            == "https://custom-nim.internal/v1/infer"
        )

    def test_cloud_metadata_unconditionally_blocked_even_with_private_flag(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("NIM_ALLOWED_HOSTS", "169.254.169.254,fd00:ec2::254,meta-rebind.internal")
        monkeypatch.setenv("NIM_ALLOW_PRIVATE_HOSTS", "true")

        with pytest.raises(ValueError, match="metadata"):
            SafeSanitizer.validate_outbound_url("https://169.254.169.254/latest/meta-data/")

        with pytest.raises(ValueError, match="metadata"):
            SafeSanitizer.validate_outbound_url("https://[fd00:ec2::254]/latest/meta-data/")

        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))],
        )
        with pytest.raises(ValueError, match="metadata"):
            SafeSanitizer.validate_outbound_url("https://meta-rebind.internal/")

    def test_safe_http_request_disables_redirects(self, monkeypatch: pytest.MonkeyPatch):
        captured: dict[str, object] = {}

        def fake_request(**kwargs):
            captured.update(kwargs)
            resp = MagicMock()
            resp.status_code = 200
            return resp

        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )
        monkeypatch.setattr("bionemo_benchmark.infra.security_sentinel.requests.request", fake_request)
        SafeSanitizer.safe_http_request("GET", "https://files.rcsb.org/download/7RPZ.pdb")
        assert captured["allow_redirects"] is False
        assert captured["verify"] is True


class TestMCPAndDOMXSSRegression:
    """Verify .antigravity/mcp.json matches exported tools and DOM XSS sink is eliminated."""

    def test_mcp_json_matches_exported_server_tools(self):
        pytest.importorskip("mcp")
        import bionemo_benchmark.mcp.server as mcp_srv

        mcp_cfg = json.loads((REPO_ROOT / ".antigravity" / "mcp.json").read_text(encoding="utf-8"))
        configured_tools = set(mcp_cfg["mcpServers"]["bionemo-local"]["enabledTools"])
        exported_tools = {
            name for name in dir(mcp_srv) if name.startswith("bionemo_") and callable(getattr(mcp_srv, name))
        }
        assert configured_tools == exported_tools

    def test_frontend_email_validator_has_no_quote_regex_or_inline_onclick(self):
        api_js = (REPO_ROOT / "js" / "cockpit" / "api.js").read_text(encoding="utf-8")
        assert "onclick=\"fixEmailTypo" not in api_js
        assert "fixBtn.addEventListener('click'" in api_js
        regex_line = next(line for line in api_js.splitlines() if "const EMAIL_STRICT_REGEX" in line)
        assert "'*" not in regex_line


class TestPhase1BInfraSecurityHardening:
    """Verify Phase 1B loopback normalization, DNS fail-closed/pinning, scrubber, motifs, and rate limiters."""

    def test_loopback_excludes_testclient_and_normalizes_ipv4_mapped(self):
        from bionemo_benchmark.infra.owner_security import OwnerSecurityManager, sign_session_token
        from bionemo_benchmark.infra.trial_limiter import TrialLimiter

        assert OwnerSecurityManager.is_loopback("testclient") is False
        assert OwnerSecurityManager.is_loopback("127.0.0.1") is True
        assert OwnerSecurityManager.is_loopback("::1") is True
        assert OwnerSecurityManager.is_loopback("::ffff:127.0.0.1") is True

        assert TrialLimiter.normalize_ip("testclient") != ("127.0.0.1", "127.0.0.1/32")
        assert TrialLimiter.normalize_ip("::ffff:127.0.0.1") == ("127.0.0.1", "127.0.0.1/32")

        with pytest.raises(ValueError):
            sign_session_token("owner", "")

    def test_dns_fail_closed_and_webhook_allowlist(self, monkeypatch: pytest.MonkeyPatch):
        from bionemo_benchmark.infra.bot_guard import dispatch_feedback_webhook

        def fail_dns(*args, **kwargs):
            raise socket.gaierror("DNS lookup failed")

        monkeypatch.setattr(socket, "getaddrinfo", fail_dns)
        with pytest.raises(ValueError, match="DNS resolution failed"):
            SafeSanitizer.validate_outbound_url("https://files.rcsb.org/download/7RPZ.pdb")

        # Slack/Discord webhook hosts rejected by default NIM allowlist, accepted by webhook allowlist
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        )
        with pytest.raises(ValueError, match="not in allowed hosts"):
            SafeSanitizer.validate_outbound_url("https://hooks.slack.com/services/T00/B00/XXX")

        monkeypatch.setenv("FEEDBACK_WEBHOOK_URL", "https://hooks.slack.com/services/T00/B00/XXX")
        monkeypatch.setattr("bionemo_benchmark.infra.security_sentinel.requests.request", lambda **kw: MagicMock(status_code=200))
        assert dispatch_feedback_webhook({"rating": 5, "comments": "Test"}) is True

    def test_smiles_no_fallback_csv_no_html_escape_and_scrubber(self, monkeypatch: pytest.MonkeyPatch):
        from bionemo_benchmark.infra.security_sentinel import BiosecurityScreener, SecretScrubber

        with pytest.raises(ValueError):
            SafeSanitizer.sanitize_chemical_smiles("")
        with pytest.raises(ValueError):
            SafeSanitizer.sanitize_chemical_smiles("   ")

        assert SafeSanitizer.sanitize_csv_cell("<script>alert(1)</script>") == "<script>alert(1)</script>"
        assert SafeSanitizer.sanitize_csv_cell("AT&T") == "AT&T"
        assert SafeSanitizer.sanitize_csv_cell("=CMD()") == "'=CMD()"

        monkeypatch.setenv("ADMIN_RESET_KEY", "super-admin-secret-9999")
        monkeypatch.setenv("BIONEMO_OWNER_BOOT_TOKEN", "boot-token-secret-value-12345")
        scrubbed = SecretScrubber.scrub(
            "ADMIN_RESET_KEY=super-admin-secret-9999 TURNSTILE_SECRET_KEY=ts_123456789 "
            "signing_key_hex=abcdef0123456789 boot-token-secret-value-12345"
        )
        assert "super-admin-secret-9999" not in scrubbed
        assert "ts_123456789" not in scrubbed
        assert "abcdef0123456789" not in scrubbed
        assert "boot-token-secret-value-12345" not in scrubbed

        # Benign human MMP catalytic sequence (HELGH) must not false-positive
        ok_mmp, _ = BiosecurityScreener.screen_target("Human MMP-1", sequence="VAAHELGHSLGLSHST")
        assert ok_mmp is True
        bad_bont, _ = BiosecurityScreener.screen_target("Unknown", sequence="MKTIIALSYIFCLVFAHELIHIVLKVT")
        assert bad_bont is False
