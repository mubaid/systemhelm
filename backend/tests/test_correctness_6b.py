"""Gate 6b (PLAN.md B5, B7, B8, B11, B16, B21 + review follow-ups).

TDD: every test below FAILS before its fix and PASSES after it.
Identity syscalls are faked like test_file_jail.py so service functions
run against real tmp dirs without privilege changes.
"""

import grp
import inspect
import json
import logging
import os
import pwd
import tarfile
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.schemas import settings as app_settings


@pytest.fixture(autouse=True)
def _fake_identity(monkeypatch):
    monkeypatch.setattr(
        pwd, "getpwnam",
        lambda username: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid()),
    )
    monkeypatch.setattr(grp, "getgrall", lambda: [])
    monkeypatch.setattr(os, "setgroups", lambda groups: None)
    monkeypatch.setattr(os, "seteuid", lambda uid: None)
    monkeypatch.setattr(os, "setegid", lambda gid: None)


def _jail(monkeypatch, root):
    monkeypatch.setattr(app_settings, "file_browse_root", str(root))


# --- B5: tar multi-path (create_archive must archive ALL resolved_paths) ---

def test_b5_tar_archive_contains_all_paths(monkeypatch, tmp_path):
    from backend.app.services import file_manager as fm
    _jail(monkeypatch, str(tmp_path))
    (tmp_path / "a.txt").write_text("aaa")
    (tmp_path / "b.txt").write_text("bbb")
    archive = str(tmp_path / "out.tar")
    result = fm.create_archive([str(tmp_path / "a.txt"), str(tmp_path / "b.txt")], archive, "tar", "root")
    assert result["status"] == "ok"
    with tarfile.open(archive, "r:") as tf:
        names = tf.getnames()
    assert "a.txt" in names
    assert "b.txt" in names


def test_b5_gztar_archive_contains_all_paths(monkeypatch, tmp_path):
    from backend.app.services import file_manager as fm
    _jail(monkeypatch, str(tmp_path))
    (tmp_path / "a.txt").write_text("aaa")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.txt").write_text("ccc")
    archive = str(tmp_path / "out.tar.gz")
    result = fm.create_archive([str(tmp_path / "a.txt"), str(sub)], archive, "gztar", "root")
    assert result["status"] == "ok"
    with tarfile.open(archive, "r:gz") as tf:
        names = tf.getnames()
    assert "a.txt" in names
    assert any(n.startswith("sub/") for n in names)


# --- B7: write_file hex ValueError -> error dict (400 at route) ---

def test_b7_write_file_invalid_hex_returns_error(monkeypatch, tmp_path):
    from backend.app.services import file_manager as fm
    _jail(monkeypatch, str(tmp_path))
    target = str(tmp_path / "f.bin")
    result = fm.write_file(target, "not-valid-hex!!", encoding="hex", username="root")
    assert result["status"] == "error"


# --- B8: list_directory propagates PermissionError; route maps to 403 ---

def test_b8_list_directory_propagates_permission_error(monkeypatch, tmp_path):
    from backend.app.services import file_manager as fm
    _jail(monkeypatch, str(tmp_path))
    with patch.object(os, "scandir", side_effect=PermissionError("denied")):
        with pytest.raises(PermissionError):
            fm.list_directory(str(tmp_path), "root")


@pytest.mark.asyncio
async def test_b8_list_route_maps_permission_error_to_403(monkeypatch):
    import backend.app.api.file_manager as fm_api
    from backend.app.main import app
    from backend.app.core.auth import create_access_token
    from datetime import timedelta
    monkeypatch.setattr(fm_api, "list_directory", lambda path, username: (_ for _ in ()).throw(PermissionError("denied")))
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/files", params={"path": "/"}, headers=headers)
    assert response.status_code == 403


# --- B11: version cache invalidation + WARNING on fetch failure ---

def test_b11_completed_upgrade_invalidates_version_cache(monkeypatch, tmp_path):
    import backend.app.services.upgrade as upgrade
    monkeypatch.setattr(upgrade, "UPGRADE_PROGRESS", str(tmp_path / "upgrade-progress.json"))
    monkeypatch.setattr(upgrade, "UPGRADE_STATUS", str(tmp_path / "upgrade-status"))
    monkeypatch.setattr(upgrade, "UPGRADE_LOCK", str(tmp_path / "upgrade.lock"))
    monkeypatch.setattr(upgrade, "UPGRADE_LOG", str(tmp_path / "upgrade.log"))
    (tmp_path / "upgrade-progress.json").write_text(json.dumps({"pid": 999999999, "started_at": "x", "log": str(tmp_path / "upgrade.log")}))
    (tmp_path / "upgrade-status").write_text("0")
    (tmp_path / ".version").write_text("9.9.9-upgraded")
    monkeypatch.setattr(upgrade.settings, "install_dir", str(tmp_path))
    monkeypatch.setattr(app_settings, "_version", "1.0.0-stale")
    result = upgrade.get_upgrade_progress()
    assert result["status"] == "ok"
    # Stale cache dropped: fresh value re-read from disk, not the stale one.
    assert result["new_version"] == "9.9.9-upgraded"
    assert app_settings._version == "9.9.9-upgraded"


def test_b11_failed_upgrade_invalidates_version_cache(monkeypatch, tmp_path):
    import backend.app.services.upgrade as upgrade
    monkeypatch.setattr(upgrade, "UPGRADE_PROGRESS", str(tmp_path / "upgrade-progress.json"))
    monkeypatch.setattr(upgrade, "UPGRADE_STATUS", str(tmp_path / "upgrade-status"))
    monkeypatch.setattr(upgrade, "UPGRADE_LOCK", str(tmp_path / "upgrade.lock"))
    monkeypatch.setattr(upgrade, "UPGRADE_LOG", str(tmp_path / "upgrade.log"))
    (tmp_path / "upgrade-progress.json").write_text(json.dumps({"pid": 999999999, "started_at": "x", "log": str(tmp_path / "upgrade.log")}))
    (tmp_path / "upgrade-status").write_text("1")
    monkeypatch.setattr(app_settings, "_version", "1.0.0-cached")
    result = upgrade.get_upgrade_progress()
    assert result["status"] == "error"
    assert app_settings._version is None


def test_b11_latest_version_fetch_failure_logs_warning(monkeypatch, caplog):
    import backend.app.services.upgrade as upgrade

    class _BoomClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a, **k):
            raise ConnectionError("net down")

    monkeypatch.setattr(upgrade.httpx, "Client", _BoomClient)
    with caplog.at_level(logging.WARNING, logger=upgrade.__name__):
        assert upgrade.get_latest_version() is None
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


# --- B16: SPA 503 when frontend not built ---

@pytest.mark.asyncio
async def test_b16_spa_missing_index_returns_503(monkeypatch):
    import backend.app.main as main_module
    from backend.app.main import app
    monkeypatch.setattr(main_module, "static_dir", main_module.Path("/nonexistent-6b-probe-dir"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/some-spa-route")
    assert response.status_code == 503
    assert response.json() == {"detail": "Frontend not built"}


# --- B21: get_container_inspect validates docker name ---

def test_b21_inspect_rejects_malicious_name_without_subprocess():
    from backend.app.services import docker as docker_service
    with patch.object(docker_service.subprocess, "run") as mock_run:
        assert docker_service.get_container_inspect("evil; rm -rf /") is None
    mock_run.assert_not_called()


def test_b21_inspect_rejects_command_substitution_without_subprocess():
    from backend.app.services import docker as docker_service
    with patch.object(docker_service.subprocess, "run") as mock_run:
        assert docker_service.get_container_inspect("$(id)") is None
    mock_run.assert_not_called()


# --- Item 9: Host header validation ---

def _public_host(header_value):
    import backend.app.api.homepage as homepage_api
    return homepage_api._parse_public_host(header_value)


def test_homepage_host_header_rejects_path():
    assert _public_host("evil.com/attack") is None


def test_homepage_host_header_rejects_credentials():
    assert _public_host("user:pass@evil.com") is None


def test_homepage_host_header_rejects_empty():
    assert _public_host("") is None


def test_homepage_host_header_accepts_ipv6_bracket():
    assert _public_host("[::1]:5252") == "::1"


def test_homepage_ipv6_public_host_builds_bracketed_url():
    from backend.app.services import homepage as homepage_service
    url = homepage_service._build_url("0.0.0.0", 5252, None, public_host="::1")
    assert url == "http://[::1]:5252"


def test_homepage_host_header_accepts_hostname_with_port():
    assert _public_host("192.168.1.50:5252") == "192.168.1.50"


# --- Item 9: _expand_ports early-exit (lazy, no list building) ---

def test_expand_ports_is_lazy_no_list_build():
    from backend.app.services import firewall as fw
    assert inspect.isgeneratorfunction(fw._expand_ports)
    gen = fw._expand_ports("22:25")
    assert iter(gen) is gen
    assert next(gen) == "22"


def test_expand_ports_refuses_sensitive_without_subprocess():
    from backend.app.services import firewall as fw
    with patch.object(fw.subprocess, "run") as mock_run:
        result = fw.add_ufw_rule("20:30", protocol="any", action="allow", from_="any")
    assert result["status"] == "error"
    assert "security risk" in result["message"].lower()
    mock_run.assert_not_called()


# --- Item 9: .env quote edge round-trip ---

def test_env_value_with_embedded_quote_round_trips(tmp_path):
    from backend.app.services import settings as settings_service
    target = tmp_path / ".env"
    target.write_text("")
    # Trailing-quote value: pre-fix parse strips the trailing quote -> red.
    settings_service._write_env_file(target, {"SYSTEMHELM_ADMIN_USERS": 'admin"OU"'})
    parsed = settings_service._parse_env_file(target)
    assert parsed["SYSTEMHELM_ADMIN_USERS"] == 'admin"OU"'
    # Space + quotes value: round-tripped pre-fix by accident; must not regress.
    target.write_text("")
    settings_service._write_env_file(target, {"SYSTEMHELM_ALLOWED_ORIGIN": 'say "hi" now'})
    parsed = settings_service._parse_env_file(target)
    assert parsed["SYSTEMHELM_ALLOWED_ORIGIN"] == 'say "hi" now'


# --- Item 10: stream locked-message PID naming ---

def test_upgrade_stream_locked_precheck_names_pids():
    import asyncio
    from backend.app.services import apt as apt_service
    locked = {"locked": True, "processes": [{"pid": "123", "command": "apt-get upgrade"}]}

    async def _collect():
        return [ev async for ev in apt_service._upgrade_stream_async_internal([])]

    with patch.object(apt_service, "check_apt_lock", return_value=locked):
        events = asyncio.run(_collect())
    assert len(events) == 1
    payload = json.loads(events[0].removeprefix("data: ").strip())
    assert payload["done"] is True
    assert "123" in payload["error"]
    assert "apt-get upgrade" in payload["error"]
