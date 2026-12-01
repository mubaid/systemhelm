"""Gate 5b validation batch: S15, S16, B23, B24, B25, B35, B36.

S15 cases live here (not in test_settings.py) to keep the batch in one
reviewable file; the existing save->read round-trip tests in
test_settings.py cover the "no regression" requirement.
"""
import os
import re
import subprocess
import sys
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.core.auth import create_access_token


# ---------------------------------------------------------------- S15 settings
from backend.app.services import settings as settings_service


def test_s15_write_env_file_rejects_newline_value(tmp_path):
    target = tmp_path / ".env"
    target.write_text("OTHER=keep\n")
    with pytest.raises(ValueError, match="Allowed Origin"):
        settings_service._write_env_file(
            target, {"SYSTEMHELM_ALLOWED_ORIGIN": "http://x\nevil=1"}
        )


def test_s15_write_env_file_rejects_carriage_return(tmp_path):
    target = tmp_path / ".env"
    with pytest.raises(ValueError, match="Allowed Origin"):
        settings_service._write_env_file(
            target, {"SYSTEMHELM_ALLOWED_ORIGIN": "http://x\revil"}
        )


def test_s15_write_env_file_quotes_values_with_spaces_or_hash(tmp_path):
    target = tmp_path / ".env"
    target.write_text("")
    settings_service._write_env_file(
        target,
        {
            "SYSTEMHELM_ALLOWED_ORIGIN": "http://example.com",
            "SYSTEMHELM_ADMIN_USERS": "root,admin user#1",
        },
    )
    content = target.read_text()
    assert "SYSTEMHELM_ALLOWED_ORIGIN=http://example.com" in content
    line = next(
        entry for entry in content.splitlines() if entry.startswith("SYSTEMHELM_ADMIN_USERS=")
    )
    assert line == 'SYSTEMHELM_ADMIN_USERS="root,admin user#1"'


def test_s15_algorithm_rejects_rs256():
    assert settings_service._validate_field("SYSTEMHELM_JWT_ALGORITHM", "RS256") is not None


def test_s15_algorithm_rejects_es256():
    assert settings_service._validate_field("SYSTEMHELM_JWT_ALGORITHM", "ES256") is not None


def test_s15_algorithm_accepts_hs_variants():
    for alg in ("HS256", "HS384", "HS512"):
        assert settings_service._validate_field("SYSTEMHELM_JWT_ALGORITHM", alg) is None


def test_s15_browse_root_rejects_nonexistent_path():
    err = settings_service._validate_field(
        "SYSTEMHELM_BROWSE_ROOT", "/nonexistent-5b-probe-dir"
    )
    assert err is not None


def test_s15_browse_root_accepts_existing_dir(tmp_path):
    assert settings_service._validate_field("SYSTEMHELM_BROWSE_ROOT", str(tmp_path)) is None


# ---------------------------------------------------------------- S16 docs
@pytest.mark.asyncio
async def test_s16_docs_disabled_by_default():
    # Wiring assertion: docs routes are unregistered. (A plain status check
    # cannot distinguish: the SPA catch-all serves index.html at /docs with
    # 200 when the frontend fixture is built, so assert "not Swagger UI".)
    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/docs")
    assert "swagger" not in response.text.lower()


def test_s16_docs_enabled_with_env_flag_subprocess():
    # App reload in-process is heavy; assert the wiring in a fresh interpreter.
    env = dict(os.environ)
    env["SYSTEMHELM_ENV"] = "test"
    env.setdefault("SYSTEMHELM_BROWSE_ROOT", "/tmp")
    env["SYSTEMHELM_ENABLE_DOCS"] = "1"
    code = (
        "from backend.app.main import app as fresh_app; "
        "assert fresh_app.docs_url is not None, 'docs_url wiring missing'; "
        "assert fresh_app.openapi_url is not None, 'openapi_url wiring missing'; "
        "print('DOCS-WIRED-OK')"
    )
    # NOTE: cwd must be the repo root (which puts `backend` on sys.path for
    # `python -c`). A hardcoded absolute checkout path was used here before
    # and broke on any other machine (including CI) with FileNotFoundError.
    repo_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, timeout=60, env=env,
        cwd=repo_root,
    )
    assert "DOCS-WIRED-OK" in proc.stdout, proc.stderr


# ---------------------------------------------------------------- B23 users
from backend.app.services import users as users_service  # noqa: E402 -- section-scoped import kept with its batch


def _ok_run(*args, **kwargs):
    return MagicMock(returncode=0, stdout="", stderr="")


def test_b23_create_user_rejects_uid_zero():
    with patch.object(users_service.subprocess, "run") as mock_run:
        result = users_service.create_user("alice", "s3cret-pw", uid=0)
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b23_create_user_rejects_system_uid():
    with patch.object(users_service.subprocess, "run") as mock_run:
        result = users_service.create_user("alice", "s3cret-pw", uid=999)
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b23_create_user_rejects_relative_home():
    with patch.object(users_service.subprocess, "run") as mock_run:
        result = users_service.create_user("alice", "s3cret-pw", home="-evil")
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b23_create_user_rejects_dotdot_home():
    with patch.object(users_service.subprocess, "run") as mock_run:
        result = users_service.create_user("alice", "s3cret-pw", home="/home/../x")
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b23_create_user_rejects_bad_group():
    with patch.object(users_service.subprocess, "run") as mock_run:
        result = users_service.create_user("alice", "s3cret-pw", groups=["Bad Group!"])
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b23_create_user_accepts_valid_groups():
    with patch.object(users_service.subprocess, "run", side_effect=_ok_run) as mock_run:
        result = users_service.create_user(
            "alice", "s3cret-pw", uid=1001, home="/home/alice", groups=["sudo"]
        )
    assert result["status"] == "ok"
    assert mock_run.called


def test_b23_delete_root_refused():
    with patch.object(users_service.subprocess, "run") as mock_run:
        result = users_service.delete_user("root")
    assert result["status"] == "error"
    mock_run.assert_not_called()


# ---------------------------------------------------------------- B24 firewall
from backend.app.services import firewall as firewall_service  # noqa: E402 -- section-scoped import kept with its batch


def test_b24_port_range_covering_sensitive_refused():
    with patch.object(firewall_service.subprocess, "run") as mock_run:
        result = firewall_service.add_ufw_rule("22:23", protocol="any", action="allow", from_="any")
    assert result["status"] == "error"
    assert "security risk" in result["message"].lower()
    mock_run.assert_not_called()


def test_b24_safe_port_range_passes_validation():
    with patch.object(
        firewall_service.subprocess, "run", side_effect=_ok_run
    ) as mock_run:
        result = firewall_service.add_ufw_rule(
            "8080:8081", protocol="tcp", action="allow", from_="any"
        )
    assert result["status"] == "ok"
    assert mock_run.called


# ---------------------------------------------------------------- B25 timers
from backend.app.services import timers as timers_service  # noqa: E402 -- section-scoped import kept with its batch


def test_b25_rejects_path_traversal_unit():
    with patch.object(timers_service.subprocess, "run") as mock_run:
        result = timers_service.trigger_timer("../x.service")
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b25_rejects_leading_dash_unit():
    with patch.object(timers_service.subprocess, "run") as mock_run:
        result = timers_service.enable_timer("-h")
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b25_rejects_missing_timer_suffix():
    with patch.object(timers_service.subprocess, "run") as mock_run:
        result = timers_service.disable_timer("foo")
    assert result["status"] == "error"
    mock_run.assert_not_called()


def test_b25_valid_unit_passes_and_uses_separator():
    with patch.object(
        timers_service.subprocess, "run", side_effect=_ok_run
    ) as mock_run:
        result = timers_service.trigger_timer("foo.timer")
    assert result["status"] == "ok"
    cmd = mock_run.call_args[0][0]
    assert "--" in cmd
    assert cmd.index("--") == len(cmd) - 2
    assert cmd[-1] == "foo.timer"


# ---------------------------------------------------------------- B35 wireguard
from backend.app.services import wireguard as wireguard_service  # noqa: E402 -- section-scoped import kept with its batch


def test_b35_empty_name_sanitizes_public_key_fallback():
    captured = {}

    def fake_open(path, mode="r", *args, **kwargs):
        captured["path"] = str(path)
        m = MagicMock()
        m.__enter__.return_value = m
        return m

    with (
        patch.object(wireguard_service, "generate_keypair", return_value=("priv", "/abc+defGHIJKLMNOP")),
        patch.object(wireguard_service, "_parse_wg_conf", return_value={"Interface": {"Address": "10.9.0.1/24"}}),
        patch.object(wireguard_service, "_check_ip_forwarding", return_value={"ok": True, "issues": []}),
        patch.object(wireguard_service, "_write_conf", return_value=None),
        patch.object(wireguard_service, "_run_wg", return_value=MagicMock(returncode=0, stdout="", stderr="")),
        patch.object(wireguard_service.subprocess, "run", return_value=MagicMock(returncode=0, stdout="srvpub", stderr="")),
        patch("builtins.open", fake_open),
        patch.object(wireguard_service.os, "chmod", return_value=None),
    ):
        result = wireguard_service.add_peer(name="", allowed_ips="10.9.0.5/32")
    assert result["status"] == "ok"
    key_dir, key_file = os.path.split(captured["path"])
    assert key_dir == wireguard_service.WG_KEYS_DIR
    assert re.fullmatch(r"[a-zA-Z0-9_-]+_private\.key", key_file), key_file
    assert key_file.startswith("_abc_def")


# ---------------------------------------------------------------- B36 homepage
from backend.app.services import homepage as homepage_service  # noqa: E402 -- section-scoped import kept with its batch


def test_b36_wildcard_uses_public_host():
    url = homepage_service._build_url("0.0.0.0", 8080, None, public_host="192.168.1.50")
    assert "192.168.1.50" in url
    assert "127.0.0.1" not in url


def test_b36_wildcard_without_public_host_unchanged():
    assert homepage_service._build_url("0.0.0.0", 8080, None) == "http://127.0.0.1:8080"
    assert homepage_service._build_url("::", 8080, None) == "http://127.0.0.1:8080"


def test_b36_explicit_host_untouched_by_public_host():
    url = homepage_service._build_url("10.0.0.5", 8080, None, public_host="192.168.1.50")
    assert "10.0.0.5" in url


def test_b36_discover_services_passes_public_host():
    ports = [{"port": 8080, "host": "0.0.0.0", "process": "", "is_loopback": False}]
    with (
        patch.object(homepage_service, "_get_listening_ports", return_value=ports),
        patch.object(homepage_service, "_try_connect", return_value=True),
    ):
        services = homepage_service.discover_services(public_host="192.168.1.50")
    assert len(services) == 1
    assert "192.168.1.50" in services[0]["url"]


@pytest.mark.asyncio
async def test_b36_api_passes_host_header():
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    with patch(
        "backend.app.api.homepage.discover_services", return_value=[]
    ) as mock_discover:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(
                "/api/homepage/services",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Origin": "http://localhost:5173",
                    "Host": "192.168.1.50:5252",
                },
            )
    assert response.status_code == 200
    _, kwargs = mock_discover.call_args
    assert kwargs.get("public_host") == "192.168.1.50"
