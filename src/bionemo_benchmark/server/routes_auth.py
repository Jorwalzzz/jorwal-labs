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

from bionemo_benchmark.infra.auth_manager import validate_email_address
from bionemo_benchmark.infra.bot_guard import (
    dispatch_feedback_webhook,
    rate_limiter,
    validate_human_submission,
    verify_turnstile_token,
)
from bionemo_benchmark.infra.security_sentinel import SecretScrubber
from bionemo_benchmark.server.serializers import (
    AUTH_COOKIE_NAME,
    auth_manager,
    client_ip,
    get_authenticated_user,
    get_client_identifiers,
    is_secure_request,
    sanitize_target_query,
    trial_limiter,
    verify_request_origin,
    with_auth_cookie,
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
    """Origin check, sanitize, and atomically reserve a trial run. Returns (error_response, ctx)."""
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

    # In production/trial mode, require authenticated researcher account and 3:00 PM IST quota
    if os.environ.get("DISABLE_TRIAL_LIMIT", "").lower() not in ("true", "1", "yes"):
        user = get_authenticated_user(request)
        if not user:
            return (
                JSONResponse(
                    status_code=401,
                    content={
                        "error": "AUTHENTICATION_REQUIRED",
                        "message": "Free trial discovery requires a researcher account. Please sign in or register (5 free runs every 24 hours, resets at 3:00 PM IST).",
                        "requires_auth": True,
                    },
                ),
                None,
            )
        decision = auth_manager.consume_run(user["id"])
        if not decision.allowed:
            return (
                JSONResponse(
                    status_code=429,
                    content={
                        "error": "DAILY_QUOTA_EXCEEDED",
                        "message": decision.message
                        or "Daily trial quota of 5 runs reached. Quota refreshes automatically at 3:00 PM IST (09:30 UTC).",
                        "quota": decision.quota_info,
                    },
                ),
                None,
            )
        request.state.quota_reservation_id = decision.reservation_id
        return None, (target, None, decision.quota_info)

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
        return with_cookie(JSONResponse(status_code=code, content=info), token), None
    return None, (target, token, info)


@router.get("/api/trial-status")
def get_trial_status(request: Request) -> Response:
    """Check remaining trial runs aligned with gate_run quota source."""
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
    if os.environ.get("DISABLE_TRIAL_LIMIT", "").lower() not in ("true", "1", "yes"):
        user = get_authenticated_user(request)
        if user:
            quota = auth_manager.get_user_quota(user["id"])
            payload = {
                **quota,
                "max_runs": quota.get("daily_limit", auth_manager.daily_limit),
                "is_locked": not bool(quota.get("allowed", True)),
                "authenticated": True,
                "requires_auth": False,
                "quota_source": "auth_manager",
            }
        else:
            cycle_info = auth_manager.get_cycle_info()
            payload = {
                "allowed": False,
                "runs_used": 0,
                "runs_remaining": 0,
                "max_runs": auth_manager.daily_limit,
                "daily_limit": auth_manager.daily_limit,
                "is_locked": False,
                "authenticated": False,
                "requires_auth": True,
                "quota_source": "auth_manager",
                "reason": "Sign in required to run discovery campaigns (5 free runs/day, resets 3:00 PM IST).",
                **cycle_info,
            }
    else:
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


@router.post("/api/auth/validate-email")
async def api_validate_email(request: Request) -> Response:
    """Validates email format, domain existence checks, typo suggestions, and disposable address detection."""
    if not verify_request_origin(request):
        return JSONResponse(
            status_code=403,
            content={
                "error": "CSRF_ORIGIN_REJECTED",
                "message": "Cross-origin request rejected.",
            },
        )
    guard_err = _enforce_bot_and_rate_guards(
        request, None, bucket="validate_email", limit=30, window_seconds=300,
        check_human=False, check_turnstile=False,
    )
    if guard_err is not None:
        return guard_err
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
    raw_email = str(body.get("email", "")).strip()
    is_valid, msg, typo, classification = validate_email_address(raw_email)
    return JSONResponse(
        {
            "valid": is_valid,
            "message": msg,
            "suggestion": typo,
            "classification": classification,
        }
    )


@router.post("/api/auth/register")
async def api_register(request: Request) -> Response:
    """Registers a new researcher account and sets HttpOnly session cookie."""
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

    def _register_sync() -> Response:
        guard_err = _enforce_bot_and_rate_guards(
            request, body, bucket="auth_register", limit=10, window_seconds=900
        )
        if guard_err is not None:
            return guard_err

        email = str(body.get("email", "")).strip()
        password = str(body.get("password", "")).strip()
        full_name = str(body.get("full_name", "")).strip()
        organization = str(body.get("organization", "")).strip()

        success, user_dict, err_msg = auth_manager.register_user(
            email=email,
            password=password,
            full_name=full_name,
            organization=organization,
        )
        if not success or not user_dict:
            return JSONResponse(
                status_code=400,
                content={"error": "REGISTRATION_FAILED", "message": err_msg},
            )

        token = auth_manager.create_token(user_dict["id"])
        quota = auth_manager.get_user_quota(user_dict["id"])
        safe_user = dict(user_dict)
        safe_user.pop("token", None)
        resp = JSONResponse(
            {
                "success": True,
                "message": "Account created successfully.",
                "user": safe_user.get("user", safe_user),
                "quota": quota,
            }
        )
        return with_auth_cookie(resp, token, request)

    return await anyio.to_thread.run_sync(_register_sync)


@router.post("/api/auth/login")
async def api_login(request: Request) -> Response:
    """Authenticates researcher and sets HttpOnly session cookie."""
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

    def _login_sync() -> Response:
        guard_err = _enforce_bot_and_rate_guards(
            request, body, bucket="auth_login", limit=20, window_seconds=900
        )
        if guard_err is not None:
            return guard_err

        email = str(body.get("email", "")).strip()
        password = str(body.get("password", "")).strip()

        success, auth_data, err_msg = auth_manager.authenticate_user(email, password)
        if not success or not auth_data:
            return JSONResponse(
                status_code=401,
                content={
                    "error": "AUTH_FAILED",
                    "message": err_msg or "Invalid credentials.",
                },
            )

        resp = JSONResponse(
            {
                "success": True,
                "user": auth_data["user"],
                "quota": auth_data["quota"],
            }
        )
        return with_auth_cookie(resp, auth_data["token"], request)

    return await anyio.to_thread.run_sync(_login_sync)


@router.post("/api/auth/demo-login")
def api_demo_login(request: Request) -> Response:
    """1-Click Evaluator Account Login (rate-limited, HttpOnly cookie)."""
    if not verify_request_origin(request):
        return JSONResponse(
            status_code=403,
            content={
                "error": "CSRF_ORIGIN_REJECTED",
                "message": "Cross-origin request rejected.",
            },
        )
    guard_err = _enforce_bot_and_rate_guards(
        request,
        None,
        bucket="auth_demo_login",
        limit=20,
        window_seconds=900,
        check_human=False,
        check_turnstile=False,
    )
    if guard_err is not None:
        return guard_err

    if hasattr(auth_manager, "authenticate_demo_evaluator"):
        success, auth_data, err_msg = auth_manager.authenticate_demo_evaluator()
    else:
        success, auth_data, err_msg = auth_manager.authenticate_user(
            "evaluator@bionemo.org", os.getenv("DEMO_EVALUATOR_PASSWORD", "")
        )
    if not success or not auth_data:
        return JSONResponse(
            status_code=500,
            content={
                "error": "DEMO_ACCOUNT_ERROR",
                "message": err_msg or "Demo account unavailable.",
            },
        )

    resp = JSONResponse(
        {
            "success": True,
            "demo": True,
            "user": auth_data["user"],
            "quota": auth_data["quota"],
        }
    )
    return with_auth_cookie(resp, auth_data["token"], request)


@router.post("/api/auth/logout")
def api_logout(request: Request) -> Response:
    """Logs out researcher session, invalidates HMAC token on server-side blocklist, and clears auth cookie."""
    if not verify_request_origin(request):
        return JSONResponse(
            status_code=403,
            content={
                "error": "CSRF_ORIGIN_REJECTED",
                "message": "Cross-origin request rejected.",
            },
        )

    token = None
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    if not token:
        token = request.cookies.get(AUTH_COOKIE_NAME)

    if token:
        auth_manager.revoke_token(token)

    resp = JSONResponse({"success": True, "message": "Logged out successfully."})
    resp.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_secure_request(request),
    )
    return resp


@router.get("/api/auth/me")
def api_get_current_user(request: Request) -> dict[str, Any]:
    """Fetches currently authenticated user and synchronized 3:00 PM IST quota."""
    user = get_authenticated_user(request)
    if user:
        quota = auth_manager.get_user_quota(user["id"])
        return {"authenticated": True, "user": user, "quota": quota}
    return {
        "authenticated": False,
        "quota": auth_manager.get_cycle_info(),
    }


@router.post("/api/feedback")
async def api_submit_feedback(request: Request) -> Response:
    """Submits authenticated researcher feedback."""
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
        user = get_authenticated_user(request)
        if not user:
            return JSONResponse(
                status_code=401,
                content={
                    "error": "AUTHENTICATION_REQUIRED",
                    "message": "You must be signed in to submit scientific feedback.",
                },
            )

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

        success, fb_entry, err_msg = auth_manager.submit_feedback(
            user_id=user["id"],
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
        return JSONResponse(
            {
                "success": True,
                "message": "Thank you! Your feedback has been recorded.",
                "feedback_id": fb_entry["id"],
                "feedback": fb_entry,
                "webhook_dispatched": webhook_sent,
            }
        )

    return await anyio.to_thread.run_sync(_submit_feedback_sync)


@router.get("/api/feedback")
def api_get_feedback(request: Request) -> Response:
    """Retrieves feedback history for authenticated researcher."""
    user = get_authenticated_user(request)
    if not user:
        return JSONResponse(
            status_code=401,
            content={
                "error": "AUTHENTICATION_REQUIRED",
                "message": "Sign in required to view feedback history.",
            },
        )
    items = auth_manager.get_feedback_for_user(user["id"])
    return JSONResponse({"feedback": items})
