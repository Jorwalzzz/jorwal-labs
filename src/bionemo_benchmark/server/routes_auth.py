"""
Authentication, session management, quota tracking, and feedback API routes.
"""

from __future__ import annotations

import hmac
import os
from typing import Any

import anyio
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from bionemo_benchmark.infra.bot_guard import (
    dispatch_feedback_webhook,
    rate_limiter,
    validate_human_submission,
    verify_turnstile_token,
)
from bionemo_benchmark.infra.security_sentinel import SecretScrubber
from bionemo_benchmark.server.serializers import (
    auth_manager,
    client_ip,
    get_authenticated_user,
    get_client_identifiers,
    sanitize_target_query,
    trial_limiter,
    verify_request_origin,
    with_cookie,
)

router: APIRouter = APIRouter()


def _enforce_bot_and_rate_guards(
    request: Request,
    body: dict[str, Any] | None,
    bucket: str,
    limit: int,
    window_seconds: int,
    check_human: bool = True,
    check_turnstile: bool = True,
) -> JSONResponse | None:
    """Enforce per-IP rate limiting, honeypot/timing traps, and optional Turnstile."""
    ip = client_ip(request)
    allowed, retry_after = rate_limiter.check_and_record(
        bucket=bucket, ip=ip, limit=limit, window_seconds=window_seconds
    )
    if not allowed:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={
                "error": "RATE_LIMITED",
                "message": f"Too many requests. Please wait {retry_after}s and try again.",
            },
        )
    if body is not None and check_human:
        is_human, err_code, err_msg = validate_human_submission(body)
        if not is_human:
            return JSONResponse(
                status_code=400,
                content={"error": err_code, "message": err_msg},
            )
    if body is not None and check_turnstile:
        ts_token = body.get("cf_turnstile_response") or body.get("turnstile_token")
        ok, ts_msg = verify_turnstile_token(
            str(ts_token) if ts_token is not None else None, remote_ip=ip
        )
        if not ok:
            return JSONResponse(
                status_code=403,
                content={"error": "BOT_VERIFICATION_FAILED", "message": ts_msg},
            )
    return None


def gate_run(
    request: Request, target: str
) -> tuple[Response | None, tuple[str, str | None, dict[str, Any]] | None]:
    """Origin check, sanitize, and atomically reserve an anonymous session quota run."""
    if not verify_request_origin(request):
        return (
            JSONResponse(
                status_code=403,
                content={
                    "error": "CSRF_ORIGIN_REJECTED",
                    "message": "Cross-origin execution blocked for security.",
                },
            ),
            None,
        )
    target = sanitize_target_query(target)
    request.state.quota_reservation_id = None

    # Owner Access Bypass: verified direct-loopback owner bypasses all trial limits
    from bionemo_benchmark.server.routes_owner import get_trial_policy

    owner_policy = get_trial_policy(request)
    if owner_policy.is_owner:
        return None, (
            target,
            None,
            {
                "unlimited": True,
                "role": "owner",
                "owner_id": owner_policy.owner_id,
                "runs_remaining": 999999,
            },
        )

    session_id, token, fp_hash, ip, ua = get_client_identifiers(request)
    allowed, info = trial_limiter.consume_trial_run(
        session_id=session_id,
        fp_hash=fp_hash,
        ip_str=ip,
        target_name=target,
        user_agent=ua,
    )
    if not allowed:
        code = 429 if info.get("error") == "GLOBAL_DAILY_LIMIT_REACHED" else 403
        return (
            with_cookie(JSONResponse(status_code=code, content=info), token, request=request),
            None,
        )
    return None, (target, token, info)


@router.get("/api/trial-status")
def get_trial_status(request: Request) -> Response:
    """Check remaining anonymous trial runs aligned with gate_run quota source."""
    from bionemo_benchmark.server.routes_owner import get_trial_policy

    owner_policy = get_trial_policy(request)
    if owner_policy.is_owner:
        return JSONResponse(
            {
                "allowed": True,
                "runs_remaining": 999999,
                "max_runs": 999999,
                "is_owner": True,
                "role": "owner",
                "owner_id": owner_policy.owner_id,
                "unlimited_trials": True,
                "is_locked": False,
                "quota_source": "owner",
                "reset_time": "Unlimited Workstation Mode",
            }
        )

    session_id, signed_token, fp_hash, cip, _ = get_client_identifiers(request)
    payload = trial_limiter.check_usage(session_id, fp_hash, cip)
    payload["quota_source"] = "trial_limiter"

    resp = with_cookie(JSONResponse(payload), signed_token, request=request)
    resp.delete_cookie(key="creator_mode", path="/")
    return resp


@router.post("/api/reset-trial")
def reset_trial(request: Request) -> Response:
    """
    Administrative Quota Reset Endpoint:
    Requires constant-time ADMIN_RESET_KEY verification plus strict anti-CSRF origin checks.
    """
    admin_key = os.environ.get("ADMIN_RESET_KEY", "").strip()
    provided_key = (request.headers.get("X-Admin-Key") or "").strip()
    if not admin_key or not hmac.compare_digest(provided_key, admin_key):
        return JSONResponse(
            status_code=403,
            content={
                "error": "UNAUTHORIZED_ADMIN_KEY",
                "message": "Access denied. Valid administrator key required to reset quota.",
            },
        )
    if not verify_request_origin(request):
        return JSONResponse(
            status_code=403,
            content={
                "error": "CSRF_ORIGIN_REJECTED",
                "message": "Cross-origin administrative action rejected.",
            },
        )

    session_id, signed_token, fp_hash, cip, _ = get_client_identifiers(request)
    trial_limiter.reset_caller(session_id, fp_hash, cip)
    resp = JSONResponse(
        {
            "success": True,
            "message": "Trial quota has been reset by administrator.",
            "trial_status": {
                "allowed": True,
                "runs_used": 0,
                "runs_remaining": trial_limiter.max_runs,
                "max_runs": trial_limiter.max_runs,
                "is_locked": False,
            },
        }
    )
    resp = with_cookie(resp, signed_token, request=request)
    resp.delete_cookie(key="creator_mode", path="/")
    return resp


@router.post("/api/feedback")
async def api_submit_feedback(request: Request) -> Response:
    """Submits rate-limited, bot-guarded anonymous researcher feedback."""
    if not verify_request_origin(request):
        return JSONResponse(
            status_code=403,
            content={
                "error": "CSRF_ORIGIN_REJECTED",
                "message": "Cross-origin request rejected.",
            },
        )
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": "INVALID_JSON", "message": "Malformed JSON payload."},
        )
    if not isinstance(body, dict):
        return JSONResponse(
            status_code=400,
            content={"error": "INVALID_PAYLOAD", "message": "Request body must be a JSON object."},
        )

    raw_target = body.get("target_name", "KRAS G12D")
    try:
        target_name = sanitize_target_query(
            str(raw_target) if raw_target is not None else "KRAS G12D"
        )
    except ValueError as ve:
        return JSONResponse(
            status_code=400,
            content={"error": "VALIDATION_FAILED", "message": SecretScrubber.scrub(str(ve))},
        )

    def _submit_feedback_sync() -> Response:
        guard_err = _enforce_bot_and_rate_guards(
            request, body, bucket="feedback_submit", limit=10, window_seconds=900
        )
        if guard_err is not None:
            return guard_err

        try:
            rating = int(body.get("rating", 5))
        except (ValueError, TypeError):
            rating = 5

        category = str(body.get("category", "General Evaluation"))[:80]
        comments = str(body.get("comments", "")).strip()[:4000]

        if not comments:
            return JSONResponse(
                status_code=400,
                content={
                    "error": "EMPTY_COMMENTS",
                    "message": "Feedback comments cannot be empty.",
                },
            )

        user = get_authenticated_user(request)
        signed_token: str | None = None
        if user:
            user_id = user["id"]
        else:
            session_id, signed_token, _, _, _ = get_client_identifiers(request)
            user_id = f"session:{session_id}"
        success, fb_entry, err_msg = auth_manager.submit_feedback(
            user_id=user_id,
            category=category,
            rating=rating,
            comments=comments,
            target_complex=target_name,
            client_ip=client_ip(request),
        )
        if not success or not fb_entry:
            return JSONResponse(
                status_code=400,
                content={"error": "FEEDBACK_FAILED", "message": err_msg},
            )
        webhook_sent = dispatch_feedback_webhook(fb_entry)
        safe_feedback = {
            "id": fb_entry.get("id"),
            "category": fb_entry.get("category"),
            "rating": fb_entry.get("rating"),
            "created_at": fb_entry.get("created_at"),
        }
        resp = JSONResponse(
            {
                "success": True,
                "message": "Thank you! Your feedback has been recorded.",
                "feedback_id": fb_entry["id"],
                "feedback": safe_feedback,
                "webhook_dispatched": webhook_sent,
            }
        )
        if signed_token is not None:
            return with_cookie(resp, signed_token, request=request)
        return resp

    return await anyio.to_thread.run_sync(_submit_feedback_sync)


@router.get("/api/feedback")
def api_get_feedback(request: Request) -> Response:
    """Retrieves feedback history strictly scoped to the caller's own session or owner."""
    from bionemo_benchmark.server.routes_owner import get_trial_policy

    owner_policy = get_trial_policy(request)
    if owner_policy.is_owner:
        items = auth_manager.get_feedback_for_user(owner_policy.owner_id)
        return JSONResponse({"feedback": items})

    user = get_authenticated_user(request)
    if user:
        items = auth_manager.get_feedback_for_user(user["id"])
        return JSONResponse({"feedback": items})

    session_id, signed_token, _, _, _ = get_client_identifiers(request)
    items = auth_manager.get_feedback_for_user(f"session:{session_id}")
    return with_cookie(JSONResponse({"feedback": items}), signed_token, request=request)
