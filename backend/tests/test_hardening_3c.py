"""Gate 3c (PLAN.md S5, B31, B32, B34): mechanical hardening tests.

S22 (script reads admin-gating) lives in ``test_authz_matrix.py`` (the matrix
home) — extended in place per the brief.

TDD: every test below FAILS before its fix and PASSES after it.
"""

import json
import shlex
from unittest.mock import MagicMock, patch

import pytest

from backend.app.services import app_store as app_store_service
from backend.app.services import apt as apt_service
from backend.app.services import firewall as firewall_service
from backend.app.services import users as users_service


# --- S5: chpasswd injection (passwords with newline/CR must be rejected) ---


@pytest.mark.parametrize("bad_pw", ["evil\nroot:hacked", "evil\rroot:hacked", "a\nb\rc"])
def test_create_user_rejects_newline_password(bad_pw):
    with patch("backend.app.services.users.subprocess.run") as mock_run:
        result = users_service.create_user("alice", bad_pw)
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_update_user_rejects_newline_password():
    with patch("backend.app.services.users.subprocess.run") as mock_run:
        result = users_service.update_user("alice", password="evil\nroot:hacked")
    assert result["status"] == "error"
    mock_run.assert_not_called()


# --- B31: App Store crash (subprocess.quote does not exist) ---

_FAKE_CATALOG = [{"id": "fake-app", "name": "Fake", "packages": ["foo", "bar+baz"]}]


def _mock_popen_success(mock_popen_cls):
    proc = MagicMock()
    proc.communicate.return_value = ("all good", None)
    proc.returncode = 0
    mock_popen_cls.return_value = proc
    return proc


def test_install_app_quotes_package_names():
    with (
        patch.object(app_store_service, "_load_catalog", return_value=_FAKE_CATALOG),
        patch("subprocess.Popen") as mock_popen_cls,
    ):
        _mock_popen_success(mock_popen_cls)
        result = app_store_service.install_app("fake-app")
    assert result["status"] == "ok"
    assert mock_popen_cls.call_count == 1
    cmd_string = mock_popen_cls.call_args[0][0][2]  # ["bash", "-c", "<cmd>"]
    for pkg in ("foo", "bar+baz"):
        assert shlex.quote(pkg) in cmd_string


def test_install_app_command_construction_no_attribute_error():
    """Command construction must not raise AttributeError (the subprocess.quote bug)."""
    with (
        patch.object(app_store_service, "_load_catalog", return_value=_FAKE_CATALOG),
        patch("subprocess.Popen", side_effect=RuntimeError("sentinel-stop")),
    ):
        with pytest.raises(RuntimeError, match="sentinel-stop"):
            app_store_service.install_app("fake-app")


@pytest.mark.parametrize(
    "evil_pkg",
    ["foo;rm -rf /", "foo$(id)", "foo`id`", "foo|cat /etc/shadow", "foo && id", "foo\nbar"],
)
def test_install_app_rejects_shell_metachar_package_names_defense_in_depth(evil_pkg):
    """Defense-in-depth layer 1: package-name validation rejects shell
    metacharacters before any subprocess is spawned (layer 2, shlex.quote
    in the apt-get command string, covers the names validation allows)."""
    catalog = [{"id": "evil-app", "name": "Evil", "packages": [evil_pkg]}]
    with (
        patch.object(app_store_service, "_load_catalog", return_value=catalog),
        patch("subprocess.Popen") as mock_popen_cls,
    ):
        result = app_store_service.install_app("evil-app")
    assert result["status"] == "error"
    assert "Invalid package name" in result["message"]
    mock_popen_cls.assert_not_called()


# --- B32: firewall rule numbers ---


def test_parse_numbered_line_carries_number():
    rule = firewall_service._parse_ufw_numbered_line("[3] 22/tcp ALLOW Anywhere")
    assert rule is not None
    assert rule.number == 3


def test_parse_unparseable_line_returns_none():
    assert firewall_service._parse_ufw_numbered_line("not a rule line") is None


# --- B34: dpkg fail-closed (never kill lock-holders / delete lock files) ---

_LOCKED = {"locked": True, "processes": [{"pid": "123", "command": "apt-get upgrade"}]}


def _ok_completed_process():
    return MagicMock(returncode=0, stdout="", stderr="")


def test_fix_dpkg_state_fail_closed_when_locked():
    with (
        patch.object(apt_service, "check_apt_lock", return_value=_LOCKED),
        patch("backend.app.services.apt.subprocess.run") as mock_run,
    ):
        result = apt_service._fix_dpkg_state()
    assert isinstance(result, dict)
    assert result["status"] == "error"
    assert "123" in result["message"]
    assert "apt-get upgrade" in result["message"]
    mock_run.assert_not_called()


def test_run_upgrade_internal_propagates_fix_error():
    fix_error = {"status": "error", "message": "locked by PID 123 (apt-get upgrade)"}
    with (
        patch.object(
            apt_service, "check_apt_lock", return_value={"locked": False, "processes": []}
        ),
        patch.object(apt_service, "_fix_dpkg_state", return_value=fix_error),
        patch("backend.app.services.apt.subprocess.run") as mock_run,
    ):
        result = apt_service._run_upgrade_internal([])
    assert result == fix_error
    dpkg_apt_calls = [
        c for c in mock_run.call_args_list if any("dpkg" in str(a) or "apt-get" in str(a) for a in c.args[0])
    ]
    assert dpkg_apt_calls == []


def test_upgrade_stream_propagates_fix_error():
    import asyncio
    fix_error = {"status": "error", "message": "locked by PID 123 (apt-get upgrade)"}

    async def _collect():
        return [ev async for ev in apt_service._upgrade_stream_async_internal([])]

    with (
        patch.object(apt_service, "check_apt_lock", return_value={"locked": False, "processes": []}),
        patch.object(apt_service, "_fix_dpkg_state", return_value=fix_error),
        patch("backend.app.services.apt.asyncio.create_subprocess_exec") as mock_exec,
    ):
        events = asyncio.run(_collect())
    assert mock_exec.call_count == 0
    assert len(events) == 1
    payload = json.loads(events[0].removeprefix("data: ").strip())
    assert payload["done"] is True
    assert payload["error"] == fix_error["message"]
