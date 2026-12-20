"""
Anti-bot & abuse protection utilities for authentication and feedback endpoints.

Provides:
1. Thread-safe per-IP sliding-window rate limiting.
2. Honeypot field & minimum submission-time validation.
3. Optional Cloudflare Turnstile server-side verification (when TURNSTILE_SECRET_KEY is set).
4. Safe non-blocking outbound webhook dispatch for researcher feedback (FEEDBACK_WEBHOOK_URL).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import defaultdict, deque
from typing import Any

import requests

from bionemo_benchmark.infra.security_sentinel import SafeSanitizer, SecretScrubber

logger = logging.getLogger("BotGuard")

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TURNSTILE_ALLOWED_HOSTS = frozenset({"challenges.cloudflare.com"})


class SlidingWindowRateLimiter:
    """Thread-safe bounded per-(bucket, ip) sliding-window rate limiter."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._key_expiry: dict[tuple[str, str], float] = {}
        self._max_keys = max_keys
        self._ops = 0

    def _prune_locked(self, now: float) -> None:
        expired = [k for k, exp in self._key_expiry.items() if exp <= now or not self._events.get(k)]
        for k in expired:
            self._events.pop(k, None)
            self._key_expiry.pop(k, None)
        while len(self._events) > self._max_keys:
            oldest_key = min(self._key_expiry, key=lambda k: self._key_expiry[k])
            self._events.pop(oldest_key, None)
            self._key_expiry.pop(oldest_key, None)

    def check_and_record(
        self,
        bucket: str,
        ip: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for the given bucket and IP."""
        if os.environ.get("DISABLE_RATE_LIMIT", "").strip().lower() in {"1", "true", "yes"}:
            return True, 0
        now = time.monotonic()
        cutoff = now - float(window_seconds)
        key = (bucket, ip or "unknown")
        with self._lock:
            self._ops += 1
            if self._ops >= 256 or len(self._events) > self._max_keys:
                self._ops = 0
                self._prune_locked(now)
            q = self._events[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(q[0] + window_seconds - now) + 1)
                self._key_expiry[key] = max(self._key_expiry.get(key, 0.0), q[-1] + window_seconds)
                return False, retry_after
            q.append(now)
            self._key_expiry[key] = now + float(window_seconds)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._key_expiry.clear()
            self._ops = 0


rate_limiter = SlidingWindowRateLimiter()


def validate_human_submission(
    body: dict[str, Any],
    min_elapsed_ms: int = 300,
) -> tuple[bool, str, str]:
    """
    Validate honeypot and form render-to-submit timing.
    Returns (is_human, error_code, error_message).
    """
    for hp_field in ("website", "company_url", "hp_field"):
        val = body.get(hp_field)
        if val is not None and str(val).strip() != "":
            return False, "BOT_HONEYPOT_TRIGGERED", "Automated submission rejected."

    rendered_at = body.get("_form_rendered_at")
    if rendered_at is not None:
        try:
            rendered_ms = float(rendered_at)
            now_ms = time.time() * 1000.0
            if rendered_ms > 0 and (now_ms - rendered_ms) < min_elapsed_ms:
                return (
                    False,
                    "BOT_TIMING_REJECTED",
                    "Submission was too fast. Please wait a moment and try again.",
                )
        except (TypeError, ValueError):
            pass

    return True, "", ""


def verify_turnstile_token(token: str | None, remote_ip: str | None = None) -> tuple[bool, str]:
    """
    Verify Cloudflare Turnstile token when TURNSTILE_SECRET_KEY is configured.
    If TURNSTILE_SECRET_KEY is unset, verification is skipped (local/CI mode).
    """
    secret = os.environ.get("TURNSTILE_SECRET_KEY", "").strip()
    if not secret:
        return True, ""

    clean_token = (token or "").strip()
    if not clean_token:
        return False, "Bot verification challenge required."

    try:
        SafeSanitizer.validate_outbound_url(
            TURNSTILE_VERIFY_URL, allowed_hosts=TURNSTILE_ALLOWED_HOSTS
        )
        payload: dict[str, str] = {"secret": secret, "response": clean_token}
        if remote_ip and remote_ip != "Unknown":
            payload["remoteip"] = remote_ip
        resp = requests.post(
            TURNSTILE_VERIFY_URL,
            data=payload,
            timeout=5.0,
            verify=True,
            allow_redirects=False,
        )
        if resp.status_code != 200:
            logger.warning("Turnstile verify returned HTTP %d", resp.status_code)
            return False, "Bot verification service unavailable."
        data = resp.json()
        if data.get("success") is True:
            return True, ""
        return False, "Bot verification failed. Please retry the challenge."
    except Exception as exc:
        logger.warning("Turnstile verification error: %s", SecretScrubber.scrub(str(exc)))
        return False, "Bot verification error."


def dispatch_feedback_webhook(entry: dict[str, Any]) -> bool:
    """
    Send feedback notification to FEEDBACK_WEBHOOK_URL (Discord/Slack/ntfy-compatible)
    in a non-blocking daemon thread. Returns True if queued, False if unconfigured/invalid.
    """
    webhook_url = os.environ.get("FEEDBACK_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return False
    webhook_hosts = SafeSanitizer.feedback_webhook_allowed_hosts()
    try:
        SafeSanitizer.validate_outbound_url(webhook_url, allowed_hosts=webhook_hosts)
    except Exception as exc:
        logger.warning(
            "FEEDBACK_WEBHOOK_URL rejected by SafeSanitizer: %s",
            SecretScrubber.scrub(str(exc)),
        )
        return False

    summary = (
        f"[BioNeMo Feedback] {entry.get('rating', 5)}/5 | "
        f"{entry.get('category', 'General')} | Target: {entry.get('target_complex', 'General')}\n"
        f"From: {entry.get('full_name', 'Researcher')} ({entry.get('email', 'unknown')}) "
        f"[{entry.get('organization', 'Independent')}]\n"
        f"Comments: {entry.get('comments', '')}"
    )
    payload = {
        "content": summary[:1900],
        "text": summary[:1900],
        "feedback": entry,
    }

    def _send() -> None:
        try:
            SafeSanitizer.safe_http_request(
                "POST",
                webhook_url,
                json_payload=payload,
                timeout=5.0,
                allowed_hosts=webhook_hosts,
            )
        except Exception as exc:
            logger.warning(
                "Feedback webhook delivery failed: %s",
                SecretScrubber.scrub(str(exc)),
            )

    t = threading.Thread(target=_send, daemon=True)
    t.start()
    return True
