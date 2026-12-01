"""Gate 5a: detached background upgrade execution with single-flight lock.

All tests are fully mocked — NEVER run a real upgrade (no real Popen,
no real flock contention outside tmp files, no real pid signalling
beyond the test process itself).
"""

import fcntl
import json
import os
import subprocess
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.core.auth import create_access_token
from backend.app.main import app


def _get_admin_headers():
    token, _ = create_access_token("testuser", expires_delta=timedelta(hours=1))
    return {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5252"}


def _isolate_state(monkeypatch, tmp_path):
    """Point upgrade module state files + install dir at tmp locations."""
    import backend.app.services.upgrade as upgrade

    monkeypatch.setattr(upgrade, "UPGRADE_LOCK", str(tmp_path / "upgrade.lock"))
    monkeypatch.setattr(upgrade, "UPGRADE_PROGRESS", str(tmp_path / "upgrade-progress.json"))
    monkeypatch.setattr(upgrade, "UPGRADE_LOG", str(tmp_path / "upgrade.log"))
    # NOTE: UPGRADE_STATUS must point at tmp_path like the other state files.
    # The old getattr-fallback re-applied the production default
    # (/var/lib/systemhelm/upgrade-status), which is writable only as root —
    # the sidecar tests failed with PermissionError for any non-root user.
    monkeypatch.setattr(upgrade, "UPGRADE_STATUS", str(tmp_path / "upgrade-status"))
    monkeypatch.setattr(upgrade.settings, "install_dir", str(tmp_path))
    # Drop any lock fd inherited from another test in this process.
    if upgrade._lock_fd is not None:
        try:
            upgrade._lock_fd.close()
        except OSError:
            pass
        upgrade._lock_fd = None
    return upgrade


def _write_script(tmp_path):
    (tmp_path / "upgrade.sh").write_text("#!/bin/bash\necho hi\n")


# --- service: already-running short-circuit ---


def test_start_when_locked_returns_error_no_second_spawn(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    _write_script(tmp_path)
    # Hold the lock like a running upgrade in another worker would.
    holder = open(upgrade.UPGRADE_LOCK, "w")
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with patch.object(upgrade.subprocess, "Popen") as mock_popen:
            result = upgrade.start_upgrade_detached()
        assert result["status"] == "error"
        assert result["message"] == "An upgrade is already running"
        mock_popen.assert_not_called()
    finally:
        try:
            fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
        finally:
            holder.close()


def test_start_when_progress_pid_alive_returns_error(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    _write_script(tmp_path)
    # Our own test-process pid is definitionally alive.
    Path(upgrade.UPGRADE_PROGRESS).write_text(
        json.dumps({"pid": os.getpid(), "started_at": "t", "log": upgrade.UPGRADE_LOG})
    )
    with patch.object(upgrade.subprocess, "Popen") as mock_popen:
        result = upgrade.start_upgrade_detached()
    assert result["status"] == "error"
    assert result["message"] == "An upgrade is already running"
    mock_popen.assert_not_called()


# --- service: successful detached start ---


def test_start_success_returns_updating_without_waiting(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    _write_script(tmp_path)

    class FakeProc:
        pid = 424242

    with patch.object(upgrade.subprocess, "Popen", return_value=FakeProc()) as mock_popen:
        started = time.monotonic()
        result = upgrade.start_upgrade_detached()
        elapsed = time.monotonic() - started

    assert result["status"] == "updating"
    assert result["message"] == "Upgrade started in background"
    assert elapsed < 1.0
    _, kwargs = mock_popen.call_args
    assert kwargs.get("start_new_session") is True
    assert kwargs.get("stderr") == subprocess.STDOUT
    assert kwargs.get("stdin") == subprocess.DEVNULL
    args, _ = mock_popen.call_args
    assert args[0][0] == "bash"
    assert args[0][1] == "-c"
    assert str(tmp_path / "upgrade.sh") in args[0][2]
    assert upgrade.UPGRADE_STATUS in args[0][2]
    record = json.loads(Path(upgrade.UPGRADE_PROGRESS).read_text())
    assert record["pid"] == 424242


# --- service: progress reporting ---


def test_progress_alive_pid_reports_updating(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    Path(upgrade.UPGRADE_PROGRESS).write_text(
        json.dumps({"pid": os.getpid(), "started_at": "t", "log": upgrade.UPGRADE_LOG})
    )
    result = upgrade.get_upgrade_progress()
    assert result["status"] == "updating"


def test_progress_dead_pid_ok_cleans_lock_files(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    Path(upgrade.UPGRADE_LOG).write_text("\n".join(f"line {i}" for i in range(30)) + "\n")
    Path(upgrade.UPGRADE_PROGRESS).write_text(
        json.dumps({"pid": 424242, "started_at": "t", "log": upgrade.UPGRADE_LOG})
    )
    Path(upgrade.UPGRADE_LOCK).write_text("")
    with patch.object(upgrade.os, "waitpid", return_value=(424242, 0)):
        result = upgrade.get_upgrade_progress()
    assert result["status"] == "ok"
    assert "line 29" in result["message"]
    assert not Path(upgrade.UPGRADE_PROGRESS).exists()
    assert not Path(upgrade.UPGRADE_LOCK).exists()


def test_progress_dead_pid_error_keeps_tail(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    Path(upgrade.UPGRADE_LOG).write_text("boom happened\n")
    Path(upgrade.UPGRADE_PROGRESS).write_text(
        json.dumps({"pid": 424242, "started_at": "t", "log": upgrade.UPGRADE_LOG})
    )
    Path(upgrade.UPGRADE_LOCK).write_text("")
    with patch.object(upgrade.os, "waitpid", return_value=(424242, 256)):
        result = upgrade.get_upgrade_progress()
    assert result["status"] == "error"
    assert "boom happened" in result["message"]
    assert not Path(upgrade.UPGRADE_PROGRESS).exists()
    assert not Path(upgrade.UPGRADE_LOCK).exists()


def test_progress_no_record_reports_idle(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    result = upgrade.get_upgrade_progress()
    assert result["status"] == "ok"


# --- service: exit-code sidecar (fail-closed) ---


def _write_progress(upgrade, pid, tmp_path):
    Path(upgrade.UPGRADE_PROGRESS).write_text(
        json.dumps({"pid": pid, "started_at": "t", "log": upgrade.UPGRADE_LOG})
    )
    Path(upgrade.UPGRADE_LOCK).write_text("")


def test_progress_sidecar_ok_from_non_spawner(monkeypatch, tmp_path):
    """Sidecar code 0 finalizes ok even though waitpid says not-our-child."""
    upgrade = _isolate_state(monkeypatch, tmp_path)
    Path(upgrade.UPGRADE_LOG).write_text("all good\n")
    _write_progress(upgrade, os.getpid(), tmp_path)
    status_path = getattr(upgrade, "UPGRADE_STATUS", str(tmp_path / "upgrade-status"))
    Path(status_path).write_text("0")
    with patch.object(upgrade.os, "waitpid", side_effect=ChildProcessError):
        result = upgrade.get_upgrade_progress()
    assert result["status"] == "ok"
    assert "all good" in result["message"]
    assert not Path(upgrade.UPGRADE_PROGRESS).exists()
    assert not Path(upgrade.UPGRADE_LOCK).exists()
    assert not Path(status_path).exists()


def test_progress_sidecar_error_from_non_spawner(monkeypatch, tmp_path):
    """Sidecar code 3 finalizes error even though pid is alive to signal-0."""
    upgrade = _isolate_state(monkeypatch, tmp_path)
    Path(upgrade.UPGRADE_LOG).write_text("boom happened\n")
    _write_progress(upgrade, os.getpid(), tmp_path)
    status_path = getattr(upgrade, "UPGRADE_STATUS", str(tmp_path / "upgrade-status"))
    Path(status_path).write_text("3")
    with patch.object(upgrade.os, "waitpid", side_effect=ChildProcessError):
        result = upgrade.get_upgrade_progress()
    assert result["status"] == "error"
    assert "boom happened" in result["message"]
    assert not Path(upgrade.UPGRADE_PROGRESS).exists()
    assert not Path(upgrade.UPGRADE_LOCK).exists()
    assert not Path(status_path).exists()


def test_progress_dead_not_our_child_no_sidecar_is_error(monkeypatch, tmp_path):
    """Fail-closed: dead foreign pid + no sidecar → error, never ok/stuck."""
    upgrade = _isolate_state(monkeypatch, tmp_path)
    Path(upgrade.UPGRADE_LOG).write_text("partial log\n")
    _write_progress(upgrade, 424242, tmp_path)
    with (
        patch.object(upgrade.os, "waitpid", side_effect=ChildProcessError),
        patch.object(upgrade.os, "kill", side_effect=ProcessLookupError),
    ):
        result = upgrade.get_upgrade_progress()
    assert result["status"] == "error"
    assert "undetermined result" in result["message"]
    assert "partial log" in result["message"]
    assert not Path(upgrade.UPGRADE_PROGRESS).exists()
    assert not Path(upgrade.UPGRADE_LOCK).exists()


# --- service: missing script ---


def test_start_missing_script_returns_error_no_spawn(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    with patch.object(upgrade.subprocess, "Popen") as mock_popen:
        result = upgrade.start_upgrade_detached()
    assert result["status"] == "error"
    mock_popen.assert_not_called()
    assert not Path(upgrade.UPGRADE_PROGRESS).exists()


# --- API wiring ---


@pytest.mark.asyncio
async def test_post_upgrade_starts_detached(monkeypatch, tmp_path):
    upgrade = _isolate_state(monkeypatch, tmp_path)
    with patch.object(
        upgrade,
        "start_upgrade_detached",
        return_value={
            "status": "updating",
            "message": "Upgrade started in background",
            "current_version": "1.0.0",
            "new_version": None,
        },
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post("/api/app/upgrade", headers=_get_admin_headers())
    assert response.status_code == 200
    assert response.json()["status"] == "updating"


@pytest.mark.asyncio
async def test_get_upgrade_progress_endpoint(monkeypatch, tmp_path):
    _isolate_state(monkeypatch, tmp_path)
    import backend.app.api.upgrade as upgrade_api

    with patch.object(
        upgrade_api.upgrade_service,
        "get_upgrade_progress",
        return_value={
            "status": "updating",
            "message": "Upgrade in progress",
            "current_version": "1.0.0",
            "new_version": None,
        },
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(
                "/api/app/upgrade/progress", headers=_get_admin_headers()
            )
    assert response.status_code == 200
    assert response.json()["status"] == "updating"


@pytest.mark.asyncio
async def test_upgrade_progress_requires_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/app/upgrade/progress")
    assert response.status_code == 401
