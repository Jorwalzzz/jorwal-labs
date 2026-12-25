"""
FastAPI application setup, security middleware, static routing, and server lifecycle.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import socket
import threading
import uuid
import webbrowser
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware

from bionemo_benchmark.infra.owner_security import (
    get_owner_boot_token_path,
    owner_security_manager,
)
from bionemo_benchmark.infra.security_sentinel import SafeSanitizer, SecretScrubber
from bionemo_benchmark.server import serializers
from bionemo_benchmark.server.routes_auth import router as auth_router
from bionemo_benchmark.server.routes_campaign import router as campaign_router
from bionemo_benchmark.server.routes_owner import router as owner_router
from bionemo_benchmark.server.routes_structure import router as structure_router
from bionemo_benchmark.server.serializers import (
    ASSETS_DIR,
    BASE_DIR,
    CSS_DIR,
    JS_DIR,
    MAX_PAYLOAD_SIZE,
    RESULTS_DIR,
    ROOT_ASSETS_DIR,
    TRUSTED_PROXIES,
    VENDOR_DIR,
    client_ip,
    in_flight_limiter,
    logger,
)

# Load environment configuration
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Fail closed by default unless explicit local opt-in is configured
if os.environ.get("DISABLE_TRIAL_LIMIT", "").lower() not in {"1", "true", "yes"}:
    os.environ.setdefault("DISABLE_TRIAL_LIMIT", "false")

@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize writable runtime directories on startup rather than at import time."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    yield


app: FastAPI = FastAPI(
    title="BioNeMo Cockpit API",
    version="2.3.0",
    lifespan=_lifespan,
)

# Explicit CORS policy restricting origins to local workstations and verified production domains
_DEFAULT_CORS_ORIGINS = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "https://jorwalzzz.github.io",
    "https://jorwal-labs.pages.dev",
    "https://jorwal-labs.jorwalnetwork.workers.dev",
]
_env_allowed_origins = os.environ.get("ALLOWED_ORIGINS", "").strip()
ALLOWED_CORS_ORIGINS = (
    [o.strip() for o in _env_allowed_origins.split(",") if o.strip()]
    if _env_allowed_origins
    else _DEFAULT_CORS_ORIGINS
)
ALLOWED_CORS_ORIGIN_REGEX = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$")

_DEFAULT_ALLOWED_HOSTS = [
    "127.0.0.1",
    "localhost",
    "*.localhost",
    "jorwalzzz.github.io",
    "jorwal-labs.pages.dev",
    "jorwal-labs.jorwalnetwork.workers.dev",
    "testserver",
]
_env_allowed_hosts = os.environ.get("ALLOWED_HOSTS", "").strip()
ALLOWED_HOSTS = (
    [h.strip() for h in _env_allowed_hosts.split(",") if h.strip()]
    if _env_allowed_hosts
    else _DEFAULT_ALLOWED_HOSTS
)

SECURITY_RESPONSE_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-BioNeMo-Backend", "fastapi"),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "geolocation=(), camera=(), microphone=(), payment=()"),
    (
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self' https://cdn.jsdelivr.net https://3dmol.org https://cdnjs.cloudflare.com blob:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: blob: https:; "
        "worker-src 'self' blob:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; "
        "connect-src 'self' https://health.api.nvidia.com https://integrate.api.nvidia.com https://files.rcsb.org https://data.rcsb.org https://raw.githubusercontent.com;",
    ),
)

_HEAVY_RATE_LIMIT_PATHS: tuple[str, ...] = (
    "/api/run",
    "/api/stream",
    "/api/redock",
    "/api/resistance/evolve",
    "/api/robot/protocol",
    "/api/dossier/pdf",
    "/api/molecule/svg",
    "/api/target/fetch",
    "/api/benchmark/speedup",
)


def _extract_allowed_cors_origin(scope: dict[str, Any] | None) -> str | None:
    if not scope:
        return None
    for raw_name, raw_val in scope.get("headers", []):
        if raw_name.lower() == b"origin":
            origin = raw_val.decode("latin-1").strip()
            if origin in ALLOWED_CORS_ORIGINS or ALLOWED_CORS_ORIGIN_REGEX.match(origin):
                return origin
            return None
    return None


def _is_https_scope(scope: dict[str, Any] | None) -> bool:
    if not scope:
        return False
    if scope.get("scheme") == "https":
        return True
    client = scope.get("client")
    peer_ip = client[0] if client else ""
    if peer_ip in TRUSTED_PROXIES or peer_ip == "::ffff:127.0.0.1":
        for raw_name, raw_val in scope.get("headers", []):
            if raw_name.lower() == b"x-forwarded-proto":
                proto = raw_val.decode("latin-1").split(",")[0].strip().lower()
                return proto == "https"
    return False


async def _send_asgi_json(
    send: Any,
    status_code: int,
    payload: dict[str, Any],
    extra_headers: dict[str, str] | None = None,
    scope: dict[str, Any] | None = None,
) -> None:
    """Emit a pure-ASGI JSON response without invoking BaseHTTPMiddleware buffering."""
    body = json.dumps(payload).encode("utf-8")
    raw_headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    for k, v in SECURITY_RESPONSE_HEADERS:
        raw_headers.append((k.lower().encode("ascii"), v.encode("ascii")))
    if _is_https_scope(scope):
        raw_headers.append(
            (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
        )
    allowed_origin = _extract_allowed_cors_origin(scope)
    if allowed_origin:
        raw_headers.append((b"access-control-allow-origin", allowed_origin.encode("ascii")))
        raw_headers.append((b"access-control-allow-credentials", b"true"))
        raw_headers.append((b"vary", b"Origin"))
    if extra_headers:
        for k, v in extra_headers.items():
            raw_headers.append((k.lower().encode("ascii"), v.encode("ascii")))
    await send({"type": "http.response.start", "status": status_code, "headers": raw_headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


class PayloadLimitASGIMiddleware:
    """Pure ASGI body size enforcement covering Content-Length and Transfer-Encoding: chunked."""

    def __init__(self, app_asgi: Any, max_bytes: int = MAX_PAYLOAD_SIZE) -> None:
        self.app = app_asgi
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method", "GET") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        for raw_name, raw_val in scope.get("headers", []):
            if raw_name.lower() == b"content-length":
                try:
                    declared_len = int(raw_val.decode("ascii").strip())
                except ValueError:
                    await _send_asgi_json(
                        send,
                        400,
                        {"error": "INVALID_CONTENT_LENGTH", "message": "Malformed Content-Length header."},
                        scope=scope,
                    )
                    return
                if declared_len < 0:
                    await _send_asgi_json(
                        send,
                        400,
                        {"error": "INVALID_CONTENT_LENGTH", "message": "Malformed Content-Length header."},
                        scope=scope,
                    )
                    return
                if declared_len > self.max_bytes:
                    await _send_asgi_json(
                        send,
                        413,
                        {
                            "error": "PAYLOAD_TOO_LARGE",
                            "message": f"Request payload exceeds {self.max_bytes // 1024}KB limit.",
                        },
                        scope=scope,
                    )
                    return

        chunks: list[bytes] = []
        total_bytes = 0
        more_body = True
        while more_body:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if chunk:
                total_bytes += len(chunk)
                if total_bytes > self.max_bytes:
                    await _send_asgi_json(
                        send,
                        413,
                        {
                            "error": "PAYLOAD_TOO_LARGE",
                            "message": f"Request payload exceeds {self.max_bytes // 1024}KB limit.",
                        },
                        scope=scope,
                    )
                    return
                chunks.append(chunk)
            more_body = bool(message.get("more_body", False))

        buffered = b"".join(chunks)
        delivered = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


class SecurityHeadersAndRateLimitASGIMiddleware:
    """Pure ASGI rate limiter and security header injector preserving unbuffered SSE streams."""

    def __init__(self, app_asgi: Any) -> None:
        self.app = app_asgi

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        req = Request(scope)
        ip = client_ip(req)
        path = scope.get("path", "")
        is_heavy = any(path == p or path.startswith(f"{p}/") for p in _HEAVY_RATE_LIMIT_PATHS)
        cost = 2.0 if is_heavy else 0.5
        allowed, retry_after = in_flight_limiter.allow_request(ip, cost=cost)
        if not allowed:
            await _send_asgi_json(
                send,
                429,
                {
                    "error": "RATE_LIMIT_EXCEEDED",
                    "message": f"Too many requests from IP {ip}. Please retry after {retry_after} seconds.",
                    "retry_after": retry_after,
                },
                extra_headers={"Retry-After": str(int(retry_after) + 1)},
                scope=scope,
            )
            return

        is_https = _is_https_scope(scope)

        async def send_wrapper(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers = MutableHeaders(scope=message)
                for k, v in SECURITY_RESPONSE_HEADERS:
                    headers[k] = v
                if is_https:
                    headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                if "server" in headers:
                    del headers["server"]
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(PayloadLimitASGIMiddleware, max_bytes=MAX_PAYLOAD_SIZE)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS", "HEAD"],
    allow_headers=["*"],
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
app.add_middleware(SecurityHeadersAndRateLimitASGIMiddleware)


@app.exception_handler(ValueError)
async def value_error_security_handler(request: Request, exc: ValueError):
    """Handles validation and biosecurity screening violations with client-friendly 400 responses."""
    err_msg = SecretScrubber.scrub(str(exc))
    return JSONResponse(
        status_code=400, content={"error": "VALIDATION_FAILED", "message": err_msg}
    )


@app.exception_handler(Exception)
async def global_security_exception_handler(request: Request, exc: Exception):
    """Global exception handler to mask internal traces and scrub secrets from logs."""
    error_id = f"sec_{uuid.uuid4().hex[:10]}"
    safe_exc_msg = SecretScrubber.scrub(str(exc))
    logger.error(
        "Internal processing error [%s] on %s %s: %s",
        error_id,
        request.method,
        request.url.path,
        safe_exc_msg,
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "INTERNAL_SERVER_ERROR",
            "message": "A secure processing exception occurred. Incident logged.",
            "incident_id": error_id,
        },
    )


# -------------------------------------------------------------------------
# Static File System Mounts & Read-Only Allowlisted Artifact Routes
# -------------------------------------------------------------------------

PUBLIC_RESULTS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "benchmark_summary.json",
        "CANDIDATE_SELECTION_DOSSIER.md",
        "FDA_IND_Section2_Briefing_KRAS_G12D.pdf",
        "ot2_synthesis_protocol_KRAS_G12D.py",
        "wetlab_sop_card_KRAS_G12D.md",
        "top_leads_docked.sdf",
        "assets/brand_logo.svg",
        "assets/brand_logo_prism.svg",
    }
)


@app.get("/data/sample_complexes.json")
def get_public_sample_complexes() -> Any:
    data_root = Path(serializers.DATA_DIR).resolve()
    candidate = (data_root / "sample_complexes.json").resolve()
    if not candidate.is_relative_to(data_root) or not candidate.is_file():
        return JSONResponse(status_code=404, content={"error": "NOT_FOUND"})
    return FileResponse(candidate, media_type="application/json")


@app.get("/data/screened_candidates_summary.csv")
def get_public_screened_candidates() -> Any:
    data_root = Path(serializers.DATA_DIR).resolve()
    candidate = (data_root / "screened_candidates_summary.csv").resolve()
    if not candidate.is_relative_to(data_root) or not candidate.is_file():
        return JSONResponse(status_code=404, content={"error": "NOT_FOUND"})
    return FileResponse(candidate, media_type="text/csv")


@app.get("/data/pdbs/{pdb_id}")
def get_public_pdb_file(pdb_id: str) -> Any:
    raw_id = pdb_id[:-4] if pdb_id.lower().endswith(".pdb") else pdb_id
    try:
        clean_id = SafeSanitizer.validate_pdb_id(raw_id)
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={"error": "INVALID_PDB_ID", "message": str(exc)},
        )
    pdbs_root = (Path(serializers.DATA_DIR) / "pdbs").resolve()
    candidate = (pdbs_root / f"{clean_id}.pdb").resolve()
    if not candidate.is_relative_to(pdbs_root) or not candidate.is_file():
        return JSONResponse(status_code=404, content={"error": "NOT_FOUND"})
    return FileResponse(candidate, media_type="chemical/x-pdb")


@app.get("/results/{filename:path}")
def get_public_result_artifact(filename: str) -> Any:
    raw_rel = filename.replace("\\", "/").lstrip("/")
    if not raw_rel or ".." in raw_rel.split("/"):
        return JSONResponse(status_code=404, content={"error": "NOT_FOUND"})
    norm_rel = posixpath.normpath(raw_rel)
    if norm_rel not in PUBLIC_RESULTS_ALLOWLIST:
        return JSONResponse(status_code=404, content={"error": "NOT_FOUND"})
    results_root = Path(serializers.RESULTS_DIR).resolve()
    candidate = (results_root / norm_rel).resolve()
    if not candidate.is_relative_to(results_root) or not candidate.is_file():
        return JSONResponse(status_code=404, content={"error": "NOT_FOUND"})
    return FileResponse(candidate)


if os.path.exists(ROOT_ASSETS_DIR):
    app.mount("/assets", StaticFiles(directory=ROOT_ASSETS_DIR), name="assets")
elif os.path.exists(ASSETS_DIR):
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")

if os.path.exists(CSS_DIR):
    app.mount("/css", StaticFiles(directory=CSS_DIR), name="css")

if os.path.exists(JS_DIR):
    app.mount("/js", StaticFiles(directory=JS_DIR), name="js")

if os.path.exists(VENDOR_DIR):
    app.mount("/vendor", StaticFiles(directory=VENDOR_DIR), name="vendor")


# -------------------------------------------------------------------------
# Include Route Handlers
# -------------------------------------------------------------------------

app.include_router(owner_router)
app.include_router(auth_router)
app.include_router(campaign_router)
app.include_router(structure_router)


# -------------------------------------------------------------------------
# CLI & Process Lifecycle
# -------------------------------------------------------------------------


def _free_port(host: str, port: int, tries: int = 20) -> int:
    """Return `port` if bindable, else the next free port (local runs only)."""
    for p in range(port, port + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, p))
                return p
            except OSError:
                continue
    return port


def main(argv: list[str] | None = None) -> None:
    """Entry point for the BioNeMo Cockpit server."""
    import uvicorn

    cloud = "PORT" in os.environ
    ap = argparse.ArgumentParser(prog="jorwal-nim", description="JORWAL NIM cockpit")
    ap.add_argument("--host", default="127.0.0.1", help="Host interface to bind (defaults to 127.0.0.1)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--local", action="store_true", help="Run in unlimited local workstation mode")
    ap.add_argument("--open", action="store_true", help="open the browser once ready")
    args = ap.parse_args(argv)

    if args.local:
        os.environ["DISABLE_TRIAL_LIMIT"] = "true"

    port = args.port if cloud else _free_port(args.host, args.port)
    owner_security_manager.get_boot_token()
    boot_path = get_owner_boot_token_path()
    if args.open:
        threading.Timer(
            1.5, webbrowser.open, [f"http://localhost:{port}/cockpit.html"]
        ).start()
    print(f"BioNeMo Discovery Cockpit: http://localhost:{port}/cockpit.html  (Ctrl+C to stop)")
    print(f"Owner Boot Token File (0600): {boot_path}")
    uvicorn.run(app, host=args.host, port=port, reload=False)


if __name__ == "__main__":
    main()
