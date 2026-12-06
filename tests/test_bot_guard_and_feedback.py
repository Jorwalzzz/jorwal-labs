"""Tests for anti-bot guards, password strength, feedback webhook, and owner feedback inbox."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from bionemo_benchmark.infra.bot_guard import (
    rate_limiter,
    validate_human_submission,
    verify_turnstile_token,
)
from bionemo_benchmark.server.app import app


def test_honeypot_and_timing_rejects_bots() -> None:
    ok_hp, code_hp, _ = validate_human_submission({"website": "https://spam.example"})
    assert not ok_hp
    assert code_hp == "BOT_HONEYPOT_TRIGGERED"

    now_ms = time.time() * 1000.0
    ok_fast, code_fast, _ = validate_human_submission({"_form_rendered_at": now_ms - 50.0})
    assert not ok_fast
    assert code_fast == "BOT_TIMING_REJECTED"

    ok_human, _, _ = validate_human_submission(
        {"website": "", "_form_rendered_at": now_ms - 1500.0}
    )
    assert ok_human


def test_turnstile_skips_when_unconfigured_and_requires_token_when_set(monkeypatch) -> None:
    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    ok, _ = verify_turnstile_token(None)
    assert ok

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret-key")
    ok_missing, msg = verify_turnstile_token("")
    assert not ok_missing
    assert "required" in msg.lower()


def test_register_honeypot_weak_password_and_rate_limit(monkeypatch) -> None:
    rate_limiter.reset()
    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    client = TestClient(app)

    # 1. Honeypot triggered -> 400
    resp_hp = client.post(
        "/api/auth/register",
        headers={"X-BioNeMo-CSRF": "1"},
        json={
            "email": "bot@stanford.edu",
            "password": "StrongPassword123!",
            "website": "http://bot-spam.example",
        },
    )
    assert resp_hp.status_code == 400
    assert resp_hp.json()["error"] == "BOT_HONEYPOT_TRIGGERED"

    # 2. Weak password (missing digit / <8 chars) -> 400
    resp_weak = client.post(
        "/api/auth/register",
        headers={"X-BioNeMo-CSRF": "1"},
        json={
            "email": "weakpass@stanford.edu",
            "password": "onlyletters",
        },
    )
    assert resp_weak.status_code == 400
    assert "letter and one number" in resp_weak.json()["message"]

    # 3. Rate limit triggers 429 after 10 attempts from same IP
    for i in range(8):
        client.post(
            "/api/auth/register",
            headers={"X-BioNeMo-CSRF": "1"},
            json={"email": f"rl_{i}@stanford.edu", "password": "short"},
        )
    resp_rl = client.post(
        "/api/auth/register",
        headers={"X-BioNeMo-CSRF": "1"},
        json={"email": "rl_over@stanford.edu", "password": "StrongPassword123!"},
    )
    assert resp_rl.status_code == 429
    assert resp_rl.json()["error"] == "RATE_LIMITED"
    rate_limiter.reset()


def test_owner_feedback_requires_owner_auth() -> None:
    client = TestClient(app)
    resp = client.get("/api/owner/feedback")
    assert resp.status_code == 403
    assert resp.json()["error"] == "OWNER_REQUIRED"
