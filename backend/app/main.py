import asyncio
import atexit
import json
import logging
import logging.handlers
import os
import queue
import shutil
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.app.api.app_store import router as store_router
from backend.app.api.apps import router as apps_router
from backend.app.api.apt import router as apt_router
from backend.app.api.auth import router as auth_router
from backend.app.api.cron import router as cron_router
from backend.app.api.deb import router as deb_router
from backend.app.api.docker import router as docker_router
from backend.app.api.file_manager import router as files_router
from backend.app.api.firewall import router as firewall_router
from backend.app.api.homepage import router as homepage_router
from backend.app.api.logs import router as logs_router
from backend.app.api.mfa import router as mfa_router
from backend.app.api.power import router as power_router
from backend.app.api.processes import router as processes_router
from backend.app.api.scripts import router as scripts_router
from backend.app.api.security import router as security_router
from backend.app.api.services import router as services_router
from backend.app.api.settings import router as settings_router
from backend.app.api.ssh import router as ssh_router
from backend.app.api.storage import router as storage_router
from backend.app.api.system import router as system_router
from backend.app.api.terminal import active_terminal_sessions_count
from backend.app.api.terminal import router as terminal_router
from backend.app.api.timers import router as timers_router
from backend.app.api.upgrade import router as upgrade_router
from backend.app.api.users import router as users_router
from backend.app.api.wireguard import router as wireguard_router
from backend.app.core.auth import verify_token
from backend.app.dependencies import requires_admin
from backend.app.schemas import settings
from backend.app.services import job_supervisor, state_db, stream_guard
from backend.app.services.observability import emit_event, metrics, request_id_var
from backend.app.services.rate_limiter import (
    LOGIN_ROUTE_SUFFIX,
    MFA_VERIFY_ROUTE_SUFFIX,
    check_rate_limit,
)
from backend.app.services.security_policy import is_disabled

AUDIT_LOG = logging.getLogger("systemhelm.audit")
logger = logging.getLogger("systemhelm")
_audit_path = "/var/log/systemhelm-audit.log"
try:
    _audit_sink: logging.Handler = logging.FileHandler(_audit_path)
    _audit_sink.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
except OSError:
    _audit_sink = logging.StreamHandler(sys.stderr)

# Non-blocking background queue writer so AUDIT_LOG.info() never stalls the event loop.
_audit_queue: queue.SimpleQueue = queue.SimpleQueue()
_audit_listener = logging.handlers.QueueListener(_audit_queue, _audit_sink, respect_handler_level=False)
_audit_listener.start()
atexit.register(_audit_listener.stop)
AUDIT_LOG.addHandler(logging.handlers.QueueHandler(_audit_queue))
AUDIT_LOG.setLevel(logging.INFO)

RATE_LIMIT_PREFIXES = [
    "/api/power", "/api/apt/upgrade", "/api/docker",
    "/api/users", "/api/files/upload", "/api/files/archive",
    "/api/files/extract", "/api/firewall", "/api/apps/uninstall", "/api/store/install",
    "/api/scripts", "/api/deb/install",
]


def _resolve_rate_key(method: str, path: str) -> str:
    if method == "DELETE":
        return "DELETE"
    if method == "POST":
        for prefix in RATE_LIMIT_PREFIXES:
            if path.startswith(prefix):
                return f"POST:{prefix}"
    return f"{method}:{path}"


def _audit_entry(user: str, request: Request, result: str, detail: str, request_id: str = "") -> str:
    return json.dumps({
        "request_id": request_id or request_id_var.get(""),
        "user": user or "anonymous",
        "ip": request.client.host if request.client else "unknown",
        "method": request.method,
        "path": str(request.url.path),
        "result": result,
        "detail": detail,
    })


class AuditRateLimiterMiddleware:
    """Pure ASGI middleware (no BaseHTTPMiddleware response buffering).

    Attaches X-Request-ID, enforces kill-switch and cross-worker SQLite rate
    limits off the event loop, records operational metrics, and emits
    structured JSON audit/error logs.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        method = request.method
        path = request.url.path
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token_ctx = request_id_var.set(req_id)

        try:
            cookie_token = request.cookies.get("api_token", "")
            auth_header = request.headers.get("Authorization", "")
            user = ""
            if auth_header.startswith("Bearer "):
                try:
                    bearer_payload = verify_token(auth_header.split(" ", 1)[1])
                    user = bearer_payload.get("sub", "") if bearer_payload else ""
                except Exception:
                    pass
            if not user and cookie_token:
                try:
                    cookie_payload = verify_token(cookie_token)
                    user = cookie_payload.get("sub", "") if cookie_payload else ""
                except Exception:
                    pass

            client_ip = request.client.host if request.client else "unknown"
            rate_user = user if user else client_ip
            ip_rate_key = ""
            credential_suffix = ""
            if method == "POST" and path == "/api/auth/login":
                credential_suffix = LOGIN_ROUTE_SUFFIX
            elif method == "POST" and path == "/api/auth/mfa/verify":
                credential_suffix = MFA_VERIFY_ROUTE_SUFFIX

            # Replay cached body for downstream handlers if we inspect a credential POST.
            replay_receive = receive
            if not user and credential_suffix:
                body_chunks: list[bytes] = []
                more_body = True
                while more_body:
                    msg = await receive()
                    if msg["type"] == "http.request":
                        body_chunks.append(msg.get("body", b""))
                        more_body = msg.get("more_body", False)
                    else:
                        break
                body_bytes = b"".join(body_chunks)

                body_sent = False

                async def _replay_receive() -> Message:
                    nonlocal body_sent
                    if not body_sent:
                        body_sent = True
                        return {"type": "http.request", "body": body_bytes, "more_body": False}
                    return await receive()

                replay_receive = _replay_receive

                try:
                    if body_bytes:
                        body_data = json.loads(body_bytes)
                        if isinstance(body_data, dict):
                            if credential_suffix == LOGIN_ROUTE_SUFFIX:
                                candidate = body_data.get("username", "")
                            else:
                                pending = verify_token(body_data.get("mfa_token", ""), "mfa_pending")
                                candidate = pending.get("sub", "") if pending else ""
                            if candidate:
                                rate_user = candidate
                except (json.JSONDecodeError, UnicodeDecodeError):
                    pass
                rate_key = f"user:{rate_user}:ip:{client_ip}:{credential_suffix}"
                ip_rate_key = f"ip:{client_ip}:{credential_suffix}"
            else:
                rate_key = f"user:{rate_user}:{_resolve_rate_key(method, path)}"

            if method not in ("GET", "HEAD", "OPTIONS") and is_disabled():
                AUDIT_LOG.info(_audit_entry(user, request, "KILLED", f"{method} {path} blocked by kill switch", req_id))
                metrics.record_request(503, 0.0)
                resp = JSONResponse(
                    status_code=503,
                    content={"detail": "Service disabled by administrator"},
                    headers={"X-Request-ID": req_id},
                )
                await resp(scope, replay_receive, send)
                return

            allowed, limit_info = await asyncio.to_thread(check_rate_limit, rate_key)
            if allowed and ip_rate_key:
                allowed, limit_info = await asyncio.to_thread(check_rate_limit, ip_rate_key)
                if not allowed:
                    rate_key = ip_rate_key
            if not allowed:
                AUDIT_LOG.info(_audit_entry(user, request, "RATE_LIMITED", f"{rate_key} exceeded", req_id))
                emit_event("rate_limited", level="WARNING", user=user or "anonymous", ip=client_ip, key=rate_key, path=path)
                metrics.record_request(429, 0.0)
                resp = JSONResponse(
                    status_code=429,
                    content={"detail": f"Rate limit exceeded. Retry after {limit_info['retry_after']}s"},
                    headers={"Retry-After": str(limit_info["retry_after"]), "X-Request-ID": req_id},
                )
                await resp(scope, replay_receive, send)
                return

            start = time.monotonic()
            status_code = 500

            async def _send_wrapper(message: Message) -> None:
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = int(message["status"])
                    headers = list(message.get("headers", []))
                    headers.append((b"x-request-id", req_id.encode("latin-1")))
                    message = {**message, "headers": headers}
                await send(message)

            try:
                await self.app(scope, replay_receive, _send_wrapper)
            except Exception as exc:
                elapsed_ms = (time.monotonic() - start) * 1000.0
                metrics.record_request(500, elapsed_ms)
                emit_event(
                    "unhandled_exception",
                    level="ERROR",
                    user=user or "anonymous",
                    method=method,
                    path=path,
                    duration_ms=round(elapsed_ms, 2),
                    error=str(exc),
                )
                raise
            else:
                elapsed_ms = (time.monotonic() - start) * 1000.0
                metrics.record_request(status_code, elapsed_ms)
                if method not in ("GET", "HEAD", "OPTIONS"):
                    AUDIT_LOG.info(
                        _audit_entry(
                            user,
                            request,
                            str(status_code),
                            f"{method} {path} {elapsed_ms / 1000.0:.3f}s",
                            req_id,
                        )
                    )
                if status_code >= 500:
                    emit_event(
                        "http_5xx",
                        level="ERROR",
                        user=user or "anonymous",
                        method=method,
                        path=path,
                        status=status_code,
                        duration_ms=round(elapsed_ms, 2),
                    )
        finally:
            request_id_var.reset(token_ctx)


class SecurityHeadersMiddleware:
    """Pure ASGI security-headers middleware (no streaming buffering)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        scheme = scope.get("scheme", "http")
        path = scope.get("path", "")
        raw_headers = dict(scope.get("headers", []))
        is_https = scheme == "https" or b"x-forwarded-proto" in raw_headers
        is_preview = path == "/api/files/preview"

        extra_headers: list[tuple[bytes, bytes]] = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"SAMEORIGIN" if is_preview else b"DENY"),
            (b"referrer-policy", b"strict-origin-when-cross-origin"),
            (b"permissions-policy", b"geolocation=(), camera=(), microphone=()"),
        ]
        if not is_preview:
            extra_headers.append((
                b"content-security-policy",
                b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                b"img-src 'self' data:; media-src 'self' blob:; frame-src 'self'; "
                b"connect-src 'self'; font-src 'self'; "
                b"frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            ))
        else:
            extra_headers.append((
                b"content-security-policy",
                b"default-src 'none'; img-src 'self' data:; media-src 'self'; "
                b"style-src 'unsafe-inline'; frame-ancestors 'self'",
            ))
        if is_https:
            extra_headers.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))

        async def _send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing_names = {k.lower() for k, _ in headers}
                for k, v in extra_headers:
                    if k not in existing_names:
                        headers.append((k, v))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send_wrapper)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.jwt_secret_key == "dev-secret-change-me":
        print("FATAL: SYSTEMHELM_JWT_SECRET is not set or still the default value.", file=sys.stderr)
        print("Generate a secure secret: python3 -c 'import secrets; print(secrets.token_hex(32))'", file=sys.stderr)
        sys.exit(1)
    yield


_DOCS_ENABLED = os.environ.get("SYSTEMHELM_ENABLE_DOCS", "").lower() in ("1", "true", "yes")

app = FastAPI(
    title="SystemHelm",
    version="1.0.0",
    lifespan=lifespan,
    **({} if _DOCS_ENABLED else {"docs_url": None, "redoc_url": None, "openapi_url": None}),
)

# CORS — explicit allow list from settings; no wildcard origins when credentials are used
if settings.allowed_origin:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.allowed_origin],
        allow_credentials=True,
        allow_methods=["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
    )

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(AuditRateLimiterMiddleware)

app.include_router(auth_router)
app.include_router(mfa_router)
app.include_router(system_router)
app.include_router(services_router)
app.include_router(processes_router)
app.include_router(apt_router)
app.include_router(power_router)
app.include_router(cron_router)
app.include_router(storage_router)
app.include_router(users_router)
app.include_router(terminal_router)
app.include_router(logs_router)
app.include_router(firewall_router)
app.include_router(timers_router)
app.include_router(files_router)
app.include_router(docker_router)
app.include_router(wireguard_router)
app.include_router(apps_router)
app.include_router(store_router)
app.include_router(scripts_router)
app.include_router(homepage_router)
app.include_router(ssh_router)
app.include_router(security_router)
app.include_router(deb_router)
app.include_router(upgrade_router)
app.include_router(settings_router)

static_dir = Path(__file__).parent / "static"
if static_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=str(static_dir / "assets")), name="assets")


@app.get("/api/health")
async def health_check():
    """Deep liveness check: verifies state-dir writability, SQLite WAL
    integrity, free disk space, and event-loop responsiveness."""
    probe_sleep = 0.01
    t0 = time.monotonic()
    await asyncio.sleep(probe_sleep)
    event_loop_lag_ms = round(max(0.0, (time.monotonic() - t0 - probe_sleep) * 1000.0), 2)

    db_health = await asyncio.to_thread(state_db.health_check)
    state_dir = state_db.get_state_dir()
    disk_free_mb: float | None = None
    try:
        usage = shutil.disk_usage(state_dir if os.path.exists(state_dir) else "/")
        disk_free_mb = round(usage.free / (1024 * 1024), 1)
    except OSError:
        disk_free_mb = None

    healthy = bool(db_health["state_dir_writable"] and db_health["db_ok"])
    payload = {
        "status": "ok" if healthy else "degraded",
        "checks": {
            "state_dir_writable": db_health["state_dir_writable"],
            "state_db": "ok" if db_health["db_ok"] else "error",
            "journal_mode": db_health["journal_mode"],
            "disk_free_mb": disk_free_mb,
            "event_loop_lag_ms": event_loop_lag_ms,
        },
    }
    if db_health.get("error"):
        payload["checks"]["error"] = db_health["error"]
    if not healthy:
        emit_event("health_check_degraded", level="ERROR", checks=payload["checks"])
        return JSONResponse(status_code=503, content=payload)
    return payload


@app.get("/api/metrics")
def get_metrics(_admin: str = Depends(requires_admin)):
    """Multi-worker aggregated operational metrics, histograms, and job status (admin-only)."""
    job_supervisor.check_stale_jobs()
    snap = metrics.snapshot()
    snap["active_terminal_sessions"] = active_terminal_sessions_count()
    snap["active_sse_streams"] = stream_guard.total_active()
    snap["recent_jobs"] = job_supervisor.list_recent_jobs(limit=10)
    return snap


@app.get("/api/metrics/prometheus", response_class=PlainTextResponse)
def get_metrics_prometheus(_admin: str = Depends(requires_admin)):
    """Prometheus text exposition format (0.0.4) aggregated across all workers (admin-only)."""
    job_supervisor.check_stale_jobs()
    body = metrics.render_prometheus(
        active_sse_streams=stream_guard.total_active(),
        active_terminal_sessions=active_terminal_sessions_count(),
    )
    return PlainTextResponse(content=body, media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="Not Found")
    index = static_dir / "index.html" if static_dir.is_dir() else None
    if index and index.is_file():
        return FileResponse(str(index))
    logger.error("Frontend not built: %s missing", static_dir / "index.html")
    return JSONResponse(status_code=503, content={"detail": "Frontend not built"})
