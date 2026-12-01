"""Regression tests for the 4 Highest-Leverage Audit Fixes:
1. Shared WAL-mode SQLite state (`state_db`) for tokens, MFA, rate limits, terminal tickets.
2. Unblocking the event loop (sync `def` routes, non-blocking SSE/apt, payload-diff logs, version cache).
3. Isolating privilege switching (`_fm_worker` subprocess + SCM_RIGHTS fd-passing, `_pty_helper` without `pty.fork`).
4. Liveness + Observability (deep `/api/health`, `/api/metrics`, `X-Request-ID`, no swallowed state errors).
"""

from __future__ import annotations

import inspect
import json
import os
import sqlite3
import stat
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.api import apt as apt_api
from backend.app.api import auth as auth_api
from backend.app.api import docker as docker_api
from backend.app.api import file_manager as fm_api
from backend.app.api import logs as logs_api
from backend.app.api import system as system_api
from backend.app.api import terminal as terminal_api
from backend.app.api import upgrade as upgrade_api
from backend.app.core.auth import create_access_token
from backend.app.main import app
from backend.app.services import apt as apt_service
from backend.app.services import file_manager as fm_service
from backend.app.services import mfa as mfa_service
from backend.app.services import rate_limiter as rl
from backend.app.services import state_db
from backend.app.services import token_store as ts
from backend.app.services import upgrade as upgrade_service
from backend.app.services.observability import metrics


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "state.db")
    monkeypatch.setenv("SYSTEMHELM_ENV", "test")
    monkeypatch.setenv("SYSTEMHELM_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(state_db, "DB_PATH", db_file)
    state_db.ensure_initialized(db_file)
    return db_file


# ============================================================ Fix 1: SQLite WAL ==


def test_fix1_sqlite_wal_mode_and_permissions(isolated_db):
    mode = stat.S_IMODE(os.stat(isolated_db).st_mode)
    assert mode == 0o600
    with state_db.read_conn() as conn:
        jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert str(jm).lower() == "wal"


def test_fix1_mfa_reads_do_not_write(isolated_db, monkeypatch):
    """mfa.status() and mfa.is_enrolled() must use read_conn, never write_tx."""
    setup = mfa_service.begin_setup("mfauser")
    code = pyotp.TOTP(setup["secret"]).now()
    ok, codes = mfa_service.activate("mfauser", code)
    assert ok and len(codes) == 10

    def forbid_write(*args, **kwargs):
        raise AssertionError("Read path must not open a write transaction")

    monkeypatch.setattr(state_db, "write_tx", forbid_write)
    assert mfa_service.is_enrolled("mfauser") is True
    st = mfa_service.status("mfauser")
    assert st["enabled"] is True
    assert st["recovery_codes_left"] == 10


def test_fix1_rate_limiter_enforces_and_evicts(isolated_db):
    """Rate limiter enforces exact counts in SQLite and evicts expired hits."""
    key = "user:alice:POST:/api/power"  # max 3 / 120s
    for _ in range(3):
        allowed, _ = rl.check_rate_limit(key)
        assert allowed is True
    allowed, info = rl.check_rate_limit(key)
    assert allowed is False
    assert info["retry_after"] >= 1

    # Backdate hits past window and verify eviction
    with state_db.write_tx() as conn:
        conn.execute(
            "UPDATE rate_limit_hits SET ts = ? WHERE bucket_key = ?",
            (time.time() - 500, key),
        )
    allowed, _ = rl.check_rate_limit(key)
    assert allowed is True


def test_fix1_legacy_json_auto_migrates(tmp_path, monkeypatch):
    """Existing mfa.json and refresh_tokens.json migrate once into SQLite."""
    now = time.time()
    (tmp_path / "refresh_tokens.json").write_text(json.dumps({
        "abc123hash": {
            "sub": "migrated_user",
            "created_at": now,
            "expires_at": now + 3600,
            "absolute_expires_at": now + 86400,
        },
        "consumed": {
            "oldhash": {"sub": "migrated_user", "consumed_at": now},
        },
    }))
    (tmp_path / "mfa.json").write_text(json.dumps({
        "users": {
            "migrated_user": {
                "enabled": True,
                "secret": "enc-secret",
                "created_at": now,
                "last_counter": 42,
                "recovery": {"h1": 0},
            }
        }
    }))
    db_file = str(tmp_path / "state.db")
    monkeypatch.setattr(state_db, "DB_PATH", db_file)
    state_db.ensure_initialized(db_file)

    assert mfa_service.is_enrolled("migrated_user") is True
    with state_db.read_conn() as conn:
        rt = conn.execute("SELECT sub FROM refresh_tokens WHERE token_hash = 'abc123hash'").fetchone()
        consumed = conn.execute("SELECT sub FROM consumed_refresh_tokens WHERE token_hash = 'oldhash'").fetchone()
    assert rt is not None and rt["sub"] == "migrated_user"
    assert consumed is not None and consumed["sub"] == "migrated_user"
    assert (tmp_path / "refresh_tokens.json.migrated").exists()
    assert (tmp_path / "mfa.json.migrated").exists()


def test_fix1_token_store_does_not_swallow_write_errors(isolated_db, monkeypatch):
    """issue_refresh_token must raise on DB failure instead of returning an unpersisted token."""
    metrics.reset_for_tests()

    def broken_tx(*args, **kwargs):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(state_db, "write_tx", broken_tx)
    with pytest.raises(sqlite3.OperationalError):
        ts.issue_refresh_token("bob")
    assert metrics.snapshot()["state_errors"].get("token_store", 0) >= 1


# ============================================================ Fix 2: Unblock Event Loop ==


def test_fix2_sync_routes_are_def_not_async():
    """Sync route handlers are plain `def` so FastAPI offloads them to the threadpool."""
    for fn in (
        auth_api.login,
        auth_api.refresh,
        auth_api.logout,
        apt_api.get_updates,
        apt_api.do_update,
        apt_api.do_upgrade,
        docker_api.get_containers,
        docker_api.pull_image_endpoint,
        logs_api.get_system_logs,
        system_api.system_stats,
        upgrade_api.get_version,
        fm_api.get_files,
        fm_api.download_file,
        fm_api.download_files_zip,
        terminal_api.terminal_ticket,
    ):
        assert not inspect.iscoroutinefunction(fn), f"{fn.__module__}.{fn.__name__} should be sync def"


@pytest.mark.asyncio
async def test_fix2_logs_stream_updates_when_entry_count_stays_constant():
    """Regression: log SSE must keep emitting when journalctl stays at 50 entries."""
    batch1 = [SimpleNamespace(model_dump=lambda i=i: {"msg": f"line-{i}"}) for i in range(50)]
    batch2 = [SimpleNamespace(model_dump=lambda i=i: {"msg": f"line-{i + 1}"}) for i in range(50)]
    batches = iter([batch1, batch2, batch2])

    def fake_get_logs(**kwargs):
        try:
            return next(batches)
        except StopIteration:
            return batch2

    with patch.object(logs_api, "get_logs", side_effect=fake_get_logs):
        gen = logs_api.build_logs_event_stream(
            poll_interval=0.01, idle_timeout=0.06, absolute_timeout=1.0
        )
        items = [item async for item in gen]
    # Must emit both batch1 AND batch2 despite both having len == 50!
    assert len(items) == 2
    assert "line-0" in items[0]
    assert "line-50" in items[1]


@pytest.mark.asyncio
async def test_fix2_system_stream_respects_absolute_timeout():
    fake_stats = SimpleNamespace(
        cpu_percent=1.0, cpu_temp=40.0, ram_total=100, ram_used=50, ram_percent=50.0,
        swap_total=0, swap_used=0, swap_percent=0.0, disk_total=100, disk_used=10,
        disk_percent=10.0, uptime_seconds=123,
    )
    with patch.object(system_api, "get_system_stats", return_value=fake_stats):
        gen = system_api.build_system_event_stream(poll_interval=0.01, absolute_timeout=0.04)
        items = [item async for item in gen]
    assert len(items) >= 1


def test_fix2_apt_uses_noninteractive_env():
    env = apt_service._noninteractive_env()
    assert env["DEBIAN_FRONTEND"] == "noninteractive"
    assert "-o" in apt_service._NONINTERACTIVE_DPKG_OPTS
    assert "Dpkg::Options::=--force-confold" in apt_service._NONINTERACTIVE_DPKG_OPTS


def test_fix2_upgrade_version_cache(monkeypatch):
    monkeypatch.setattr(upgrade_service, "_version_cache", None)
    calls = {"n": 0}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"tag_name": "v9.9.9", "body": "notes", "published_at": "2026-01-01"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, *args, **kwargs):
            calls["n"] += 1
            return FakeResp()

    monkeypatch.setattr(upgrade_service.httpx, "Client", FakeClient)
    try:
        first = upgrade_service.get_latest_version()
        second = upgrade_service.get_latest_version()
        assert first == ("9.9.9", "notes", "2026-01-01")
        assert second == first
        assert calls["n"] == 1
    finally:
        upgrade_service._version_cache = None


# ============================================================ Fix 3: Isolate Privilege Switching ==


def test_fix3_terminal_does_not_call_pty_fork():
    import ast

    tree = ast.parse(inspect.getsource(terminal_api))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "pty" and node.func.attr == "fork":
                raise AssertionError("terminal.py must not call pty.fork()")
    assert hasattr(terminal_api, "_spawn_terminal_pty")


def test_fix3_fm_worker_isolated_list_and_download(monkeypatch):
    """Run `_fm_worker` subprocess directly (as `nobody` when root) and verify
    parent process EUID is never mutated and SCM_RIGHTS fd-passing works."""
    import pwd
    import shutil
    import tempfile

    try:
        pwd.getpwnam("nobody")
    except KeyError:
        pytest.skip("nobody user not available")

    if os.geteuid() != 0:
        pytest.skip("Privilege drop test requires running as root")

    # Create dir directly under /tmp (0755) so `nobody` can traverse it, unlike pytest's 0700 tmp_path.
    work_dir = tempfile.mkdtemp(prefix="systemhelm-iso-", dir="/tmp")
    try:
        os.chmod(work_dir, 0o755)
        test_file = os.path.join(work_dir, "hello.txt")
        with open(test_file, "w") as f:
            f.write("isolated-ok")
        os.chmod(test_file, 0o644)

        monkeypatch.setattr(fm_service.app_settings, "file_browse_root", work_dir)

        def forbid_seteuid(*args, **kwargs):
            raise AssertionError("Parent process must never call os.seteuid for isolated ops")

        monkeypatch.setattr(os, "seteuid", forbid_seteuid)
        monkeypatch.setattr(os, "setegid", forbid_seteuid)
        monkeypatch.setattr(os, "setgroups", forbid_seteuid)

        entries = fm_service.list_directory(work_dir, "nobody")
        assert [e.name for e in entries] == ["hello.txt"]

        content = fm_service.read_file(test_file, "nobody")
        assert content.content == "isolated-ok"

        fd, size, filename = fm_service._open_download_isolated(
            "nobody", test_file, 50 * 1024 * 1024, lambda: None
        )
        try:
            assert filename == "hello.txt"
            assert size == len("isolated-ok")
            assert os.read(fd, 64) == b"isolated-ok"
        finally:
            os.close(fd)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


# ============================================================ Fix 4: Liveness + Observability ==


@pytest.mark.asyncio
async def test_fix4_health_check_ok_and_request_id(isolated_db):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/health", headers={"X-Request-ID": "req-test-123"})
    assert resp.status_code == 200
    assert resp.headers.get("x-request-id") == "req-test-123"
    body = resp.json()
    assert body["status"] == "ok"
    assert body["checks"]["state_dir_writable"] is True
    assert body["checks"]["state_db"] == "ok"
    assert body["checks"]["journal_mode"] == "wal"
    assert isinstance(body["checks"]["event_loop_lag_ms"], (int, float))
    assert isinstance(body["checks"]["disk_free_mb"], (int, float))


@pytest.mark.asyncio
async def test_fix4_health_check_degraded_returns_503(monkeypatch):
    monkeypatch.setattr(
        state_db,
        "health_check",
        lambda: {
            "db_ok": False,
            "journal_mode": None,
            "state_dir_writable": False,
            "error": "read-only filesystem",
        },
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["checks"]["state_dir_writable"] is False
    assert "read-only filesystem" in body["checks"]["error"]


@pytest.mark.asyncio
async def test_fix4_metrics_endpoint_admin_only(isolated_db):
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unauth = await client.get("/api/metrics")
        assert unauth.status_code == 401
        resp = await client.get("/api/metrics", headers={"Authorization": f"Bearer {token}"})
        prom = await client.get("/api/metrics/prometheus", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert "requests_total" in data
    assert "rate_limited_429_total" in data
    assert "errors_5xx_total" in data
    assert "stream_guard_rejections_total" in data
    assert "subprocess_timeouts_total" in data
    assert "request_duration_ms_buckets" in data
    assert "active_terminal_sessions" in data
    assert "active_sse_streams" in data
    assert "recent_jobs" in data

    assert prom.status_code == 200
    assert "text/plain" in prom.headers.get("content-type", "")
    assert "systemhelm_requests_total" in prom.text
    assert 'systemhelm_request_duration_ms_bucket{le="50"}' in prom.text
    assert "systemhelm_active_sse_streams" in prom.text
    assert "systemhelm_active_terminal_sessions" in prom.text


# ============================================================ Follow-up 4 Fixes ==


def test_followup1_cross_worker_terminal_session_takeover(isolated_db):
    """Worker 2 (empty local ACTIVE_SESSIONS) terminates Worker 1's shell via SQLite."""
    import subprocess
    import sys

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        # Simulate Worker 1 registering the session in SQLite while Worker 2 has empty local state.
        with state_db.write_tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO terminal_sessions (username, pid, worker_pid, created_at) "
                "VALUES (?, ?, ?, ?)",
                ("takeover_user", proc.pid, 999998, time.time()),
            )
        terminal_api.ACTIVE_SESSIONS.pop("takeover_user", None)

        terminal_api._takeover_existing_session("takeover_user")
        rc = proc.wait(timeout=5)
        assert rc != 0  # killed by SIGKILL
        with state_db.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM terminal_sessions WHERE username = 'takeover_user'"
            ).fetchone()
        assert row is None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_followup2_job_supervisor_dead_letter_and_docker_timeout(isolated_db, monkeypatch):
    """Watchdog detects dead PIDs and stale heartbeats; docker pull timeout records metrics."""
    import subprocess
    from backend.app.services import docker as docker_service
    from backend.app.services import job_supervisor

    metrics.reset_for_tests()
    # Dead PID job -> dead_letter
    dead_id = job_supervisor.start_job("self_upgrade", pid=999999, detail="dead test")
    # Stale heartbeat job -> dead_letter
    stale_id = job_supervisor.start_job("apt_upgrade", pid=None, detail="stale test")
    with state_db.write_tx() as conn:
        conn.execute(
            "UPDATE background_jobs SET heartbeat_at = ? WHERE job_id = ?",
            (time.time() - 1200, stale_id),
        )

    dead_letters = job_supervisor.check_stale_jobs(max_idle_seconds=600)
    ids = {d["job_id"] for d in dead_letters}
    assert dead_id in ids and stale_id in ids
    assert metrics.snapshot()["job_dead_letters_total"] >= 2

    # Docker pull timeout records subprocess_timeouts_total
    def fake_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="docker pull", timeout=300)

    monkeypatch.setattr(docker_service.subprocess, "run", fake_timeout)
    res = docker_service.pull_image("nginx", "latest")
    assert res["status"] == "error"
    assert "timed out" in res["message"]
    assert metrics.snapshot()["subprocess_timeouts_total"] >= 1


@pytest.mark.asyncio
async def test_followup2_apt_stream_watchdog_kills_hung_process(isolated_db, monkeypatch):
    """APT stream watchdog kills a silent process after APT_LINE_IDLE_TIMEOUT."""
    import asyncio
    import sys

    metrics.reset_for_tests()
    monkeypatch.setattr(apt_service, "APT_LINE_IDLE_TIMEOUT", 0.15)
    monkeypatch.setattr(apt_service, "check_apt_lock", lambda: {"locked": False, "processes": []})
    monkeypatch.setattr(
        apt_service,
        "_fix_dpkg_state",
        lambda: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )

    real_exec = asyncio.create_subprocess_exec

    async def fake_exec(*args, **kwargs):
        return await real_exec(
            sys.executable, "-c", "import time; time.sleep(30)",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

    monkeypatch.setattr(apt_service.asyncio, "create_subprocess_exec", fake_exec)
    events = [ev async for ev in apt_service._upgrade_stream_async_internal([])]
    assert events
    last = json.loads(events[-1].removeprefix("data: ").strip())
    assert last["done"] is True
    assert last["returncode"] == 124
    assert "watchdog" in last["error"].lower()
    assert metrics.snapshot()["subprocess_timeouts_total"] >= 1


def test_followup4_nonblocking_audit_queue_and_shared_stream_guard(isolated_db):
    """AUDIT_LOG uses QueueHandler; stream_guard shares slots in SQLite & prunes dead workers."""
    import logging.handlers
    from backend.app import main as main_mod
    from backend.app.services import stream_guard

    assert any(isinstance(h, logging.handlers.QueueHandler) for h in main_mod.AUDIT_LOG.handlers)

    metrics.reset_for_tests()
    stream_guard.reset_for_tests("shared_user")
    # Insert a stale slot owned by a non-existent worker PID; acquire() must prune it.
    with state_db.write_tx() as conn:
        conn.execute(
            "INSERT INTO stream_slots (slot_id, username, worker_pid, acquired_at) "
            "VALUES ('stale-slot', 'shared_user', 999997, ?)",
            (time.time(),),
        )
    assert stream_guard.acquire("shared_user") is True
    assert stream_guard.acquire("shared_user") is True
    assert stream_guard.acquire("shared_user") is True
    assert stream_guard.acquire("shared_user") is False
    assert metrics.snapshot()["stream_guard_rejections_total"] >= 1
    stream_guard.reset_for_tests("shared_user")


# ============================================================ File Preview Endpoint ==


@pytest.mark.asyncio
async def test_file_preview_inline_range_and_headers(tmp_path, monkeypatch):
    """GET /api/files/preview serves allowlisted media/PDF inline with Range 206 support."""
    import grp
    import pwd

    monkeypatch.setattr(
        pwd, "getpwnam",
        lambda u: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid()),
    )
    monkeypatch.setattr(grp, "getgrall", lambda: [])
    monkeypatch.setattr(fm_service.app_settings, "file_browse_root", str(tmp_path))

    png_bytes = b"\x89PNG\r\n\x1a\n0123456789"
    png = tmp_path / "sample.png"
    png.write_bytes(png_bytes)

    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\nhello")

    svg = tmp_path / "icon.svg"
    svg.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>")

    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://test"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Full PNG inline preview
        r_png = await client.get("/api/files/preview", params={"path": str(png)}, headers=headers)
        assert r_png.status_code == 200
        assert r_png.headers["content-type"] == "image/png"
        assert "inline" in r_png.headers["content-disposition"]
        assert r_png.headers["accept-ranges"] == "bytes"
        assert r_png.content == png_bytes

        # HTTP Range partial content (206) for video/audio seeking
        r_range = await client.get(
            "/api/files/preview",
            params={"path": str(png)},
            headers={**headers, "Range": "bytes=0-3"},
        )
        assert r_range.status_code == 206
        assert r_range.headers["content-range"] == f"bytes 0-3/{len(png_bytes)}"
        assert r_range.content == b"\x89PNG"

        # Invalid range -> 416
        r_bad = await client.get(
            "/api/files/preview",
            params={"path": str(png)},
            headers={**headers, "Range": "bytes=999-1000"},
        )
        assert r_bad.status_code == 416

        # PDF allows SAMEORIGIN framing
        r_pdf = await client.get("/api/files/preview", params={"path": str(pdf)}, headers=headers)
        assert r_pdf.status_code == 200
        assert r_pdf.headers["content-type"] == "application/pdf"
        assert r_pdf.headers["x-frame-options"] == "SAMEORIGIN"

        # SVG gets strict sandbox CSP
        r_svg = await client.get("/api/files/preview", params={"path": str(svg)}, headers=headers)
        assert r_svg.status_code == 200
        assert "sandbox" in r_svg.headers["content-security-policy"]
