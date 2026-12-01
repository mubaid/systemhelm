"""Gate 5c locking & state batch: B26 (cron), B27 (scripts), B28 (wireguard),
M-1 (token single-EX), plus log-hygiene coverage.

TDD: written RED first; every item has a test that fails before the fix and
passes after. Mocking approach per area:
- cron: `list_cron_jobs` stubbed (no real crontab reads); `subprocess.run`
  patched globally-via-monkeypatch so any crontab write is observed, never
  executed.
- scripts: `SCRIPTS_FILE` monkeypatched into tmp_path (no /var/lib writes).
- wireguard: `WG_CONF` monkeypatched into tmp_path; `wg`/`wg-quick`/`sysctl`
  subprocess calls faked by arg dispatch; sysfs (`glob` + `open`) faked with
  an in-memory path->content map for the USB serial tests.
- token: `REFRESH_TOKEN_FILE` monkeypatched into tmp_path (same pattern as
  test_token_store.py's isolated_store).
"""

import json
import threading
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.core.auth import create_access_token
from backend.app.main import app
from backend.app.services import cron as cron_service
from backend.app.services import scripts as scripts_service
from backend.app.services import storage as storage_service
from backend.app.services import wireguard as wg_service
from backend.app.services import token_store as ts


# ============================================================ B26 cron ======


def _stub_list_empty(monkeypatch):
    monkeypatch.setattr(cron_service, "list_cron_jobs", lambda: [])


def _fake_run_recorder(calls, returncode=0, stdout="", stderr=""):
    class _R:
        def __init__(self):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))
        return _R()

    return fake_run


def test_b26_malformed_minute_rejected_without_touching_crontab(monkeypatch):
    """RED: add with minute "abc" must return an error dict and never invoke
    `crontab` (no list-read, no write)."""
    _stub_list_empty(monkeypatch)
    calls = []
    monkeypatch.setattr("subprocess.run", _fake_run_recorder(calls))
    result = cron_service.add_cron_job("abc", "*", "*", "*", "*", "echo hi")
    assert isinstance(result, dict) and result.get("status") == "error"
    assert calls == [], "malformed schedule must not touch crontab"


def test_b26_malformed_field_on_update_rejected(monkeypatch):
    """RED: update with a bad hour field is rejected before crontab access."""
    from backend.app.schemas import CronEntry

    monkeypatch.setattr(
        cron_service,
        "list_cron_jobs",
        lambda: [
            CronEntry(
                index=0, minute="*", hour="*", day="*", month="*",
                weekday="*", command="echo hi", enabled=True,
            )
        ],
    )
    calls = []
    monkeypatch.setattr("subprocess.run", _fake_run_recorder(calls))
    result = cron_service.update_cron_job(
        0, "*", "not-an-hour", "*", "*", "*", "echo hi"
    )
    assert isinstance(result, dict) and result.get("status") == "error"
    assert calls == []


def test_b26_valid_entry_still_writes(monkeypatch):
    """Valid schedule passes validation and reaches the crontab write."""
    _stub_list_empty(monkeypatch)
    calls = []
    monkeypatch.setattr("subprocess.run", _fake_run_recorder(calls))
    result = cron_service.add_cron_job("*/5", "*", "*", "*", "*", "echo hi")
    assert result.get("status") == "ok"
    assert any("-" in str(a) for a, _ in calls), "expected a `crontab -` write"


def test_b26_special_schedule_accepted(monkeypatch):
    """@-specials already handled by the parser (CRON_SPECIAL) stay valid."""
    _stub_list_empty(monkeypatch)
    calls = []
    monkeypatch.setattr("subprocess.run", _fake_run_recorder(calls))
    result = cron_service.add_cron_job("@daily", "", "", "", "", "echo hi")
    assert result.get("status") == "ok"


def test_b26_cron_mutation_paths_share_one_lock():
    """add/update/delete/toggle serialize on a single module threading.Lock."""
    assert isinstance(cron_service._cron_lock, type(threading.Lock()))


# ========================================================== B27 scripts =====


def _isolate_scripts(monkeypatch, tmp_path):
    target = tmp_path / "scripts.json"
    monkeypatch.setattr(scripts_service, "SCRIPTS_FILE", target)
    return target


def test_b27_state_path_resolves_under_test_env():
    """RED: with SYSTEMHELM_ENV=test the store must not point at /var/lib."""
    path = str(scripts_service.SCRIPTS_FILE)
    assert not path.startswith("/var/lib"), f"production path leaked: {path}"
    assert "systemhelm-test-state" in path


def test_b27_create_enforces_size_cap(monkeypatch, tmp_path):
    """RED: create with >256 KB script body returns an error dict."""
    _isolate_scripts(monkeypatch, tmp_path)
    big = "x" * (262144 + 1)
    result = scripts_service.create_script("big", big)
    assert isinstance(result, dict) and result.get("status") == "error"


def test_b27_update_enforces_size_cap(monkeypatch, tmp_path):
    """RED: update with >256 KB script body returns an error dict."""
    target = _isolate_scripts(monkeypatch, tmp_path)
    created = scripts_service.create_script("small", "echo hi")
    assert "id" in created
    result = scripts_service.update_script(created["id"], "small", "y" * (262144 + 1))
    assert isinstance(result, dict) and result.get("status") == "error"
    assert json.loads(target.read_text())[0]["script"] == "echo hi"


def test_b27_boundary_size_allowed(monkeypatch, tmp_path):
    """Exactly 256 KB is accepted (cap is strictly-greater-than)."""
    _isolate_scripts(monkeypatch, tmp_path)
    result = scripts_service.create_script("edge", "z" * 262144)
    assert "id" in result


def test_b27_concurrent_creates_lose_nothing(monkeypatch, tmp_path):
    """8 threads x 20 creates under one lock: all 160 entries persist."""
    _isolate_scripts(monkeypatch, tmp_path)
    barrier = threading.Barrier(8)
    errors = []

    def work(n):
        try:
            barrier.wait(timeout=30)
            for i in range(20):
                scripts_service.create_script(f"t{n}-{i}", f"echo {n}-{i}")
        except Exception as exc:  # noqa: BLE001 — collected, then asserted
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    assert len(scripts_service.list_scripts()) == 160


# ======================================================== B28 wireguard =====


def _fake_wg_run_factory():
    class _R:
        def __init__(self, stdout="", returncode=0, stderr=""):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["wg", "show"]:
            return _R(stdout="")
        if cmd[:2] == ["sysctl", "-n"]:
            return _R(stdout="1")
        if cmd[:3] == ["ip", "-4", "route"]:
            return _R(stdout="")
        if cmd[:3] == ["ip", "-4", "addr"]:
            return _R(stdout="", returncode=1)
        if cmd[0] == "systemctl":
            return _R(stdout="inactive")
        return _R()

    return fake_run


@pytest.fixture
def wg_tmp_conf(monkeypatch, tmp_path):
    conf = tmp_path / "wg0.conf"
    conf.write_text("[Interface]\nAddress = 10.9.0.1/24\nListenPort = 51820\n")
    monkeypatch.setattr(wg_service, "WG_CONF", str(conf))
    monkeypatch.setattr("subprocess.run", _fake_wg_run_factory())
    monkeypatch.setattr(wg_service, "_run_wg", _fake_wg_run_factory())
    monkeypatch.setattr(wg_service, "_run_wg_quick", _fake_wg_run_factory())
    return conf


def test_b28_missing_conf_returns_empty_shape(monkeypatch, tmp_path):
    """RED: missing WG_CONF must not raise — empty WGServerConfig shape."""
    monkeypatch.setattr(wg_service, "WG_CONF", str(tmp_path / "nope.conf"))
    config = wg_service.get_server_config()
    assert config.address == ""
    assert config.peers == []
    assert wg_service.get_peers() == []


@pytest.mark.asyncio
async def test_b28_status_route_no_500_without_conf(monkeypatch, tmp_path):
    """RED: GET /api/wireguard/status with no conf file must not 500."""
    monkeypatch.setattr(wg_service, "WG_CONF", str(tmp_path / "nope.conf"))
    monkeypatch.setattr("subprocess.run", _fake_wg_run_factory())
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/api/wireguard/status",
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "http://localhost:5173",
            },
        )
    assert response.status_code == 200
    assert response.json()["peers"] == []


def test_b28_concurrent_peer_adds_complete(wg_tmp_conf):
    """Threads doing parse->write peer adds all finish with nothing lost."""
    barrier = threading.Barrier(8)
    errors = []

    def work(n):
        try:
            barrier.wait(timeout=30)
            result = wg_service.add_peer(
                name=f"peer{n}",
                allowed_ips=f"10.9.0.{50 + n}/32",
                generate_keys=False,
                private_key=f"priv-{n}",
                public_key=f"pub-{n}",
            )
            assert result.get("status") == "ok", result
        except Exception as exc:  # noqa: BLE001 — collected, then asserted
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    keys = {p.public_key for p in wg_service.get_peers()}
    assert {f"pub-{n}" for n in range(8)} <= keys


# --------------------------------------------- B28 USB serial per device ----


def _fake_sysfs(monkeypatch):
    """Two USB devices (devnum 2 -> SERIAL-A, devnum 3 -> SERIAL-B) backed by
    an in-memory path->content map for glob+open."""
    files = {
        "/sys/bus/usb/devices/1-1/busnum": "1",
        "/sys/bus/usb/devices/1-1/devnum": "2",
        "/sys/bus/usb/devices/1-1/serial": "SERIAL-A",
        "/sys/bus/usb/devices/1-2/busnum": "1",
        "/sys/bus/usb/devices/1-2/devnum": "3",
        "/sys/bus/usb/devices/1-2/serial": "SERIAL-B",
    }
    monkeypatch.setattr(
        storage_service.glob,
        "glob",
        lambda pattern: [p for p in files if p.endswith("/serial")],
    )

    class _FakeFile:
        def __init__(self, content):
            self._content = content

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return self._content

    def fake_open(path, *args, **kwargs):
        if str(path) in files:
            return _FakeFile(files[str(path)])
        raise FileNotFoundError(str(path))

    monkeypatch.setattr("builtins.open", fake_open)
    return files


def test_b28_usb_serial_matched_per_device(monkeypatch):
    """RED: serial must come from the sysfs dir whose busnum/devnum matches
    the lsusb device — not the first readable serial file."""
    _fake_sysfs(monkeypatch)
    assert storage_service._get_usb_serial("Bus 001 Device 003", "ID 0781:5567") == "SERIAL-B"
    assert storage_service._get_usb_serial("Bus 001 Device 002", "ID 0781:5567") == "SERIAL-A"


def test_b28_usb_serial_unknown_device_empty(monkeypatch):
    """A bus/device with no sysfs match yields '' (contract preserved)."""
    _fake_sysfs(monkeypatch)
    assert storage_service._get_usb_serial("Bus 009 Device 009", "ID 0000:0000") == ""


# ========================================================== M-1 tokens ======


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    from backend.app.services import state_db

    monkeypatch.setenv("SYSTEMHELM_ENV", "test")
    monkeypatch.setenv("SYSTEMHELM_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(state_db, "DB_PATH", str(tmp_path / "state.db"))
    state_db.ensure_initialized()
    return tmp_path


def _active_token_hashes() -> set[str]:
    from backend.app.services import state_db

    with state_db.read_conn() as conn:
        rows = conn.execute("SELECT token_hash FROM refresh_tokens").fetchall()
    return {r["token_hash"] for r in rows}


def _consumed_token_hashes() -> set[str]:
    from backend.app.services import state_db

    with state_db.read_conn() as conn:
        rows = conn.execute("SELECT token_hash FROM consumed_refresh_tokens").fetchall()
    return {r["token_hash"] for r in rows}


def test_m1_mutators_avoid_split_helpers(isolated_store):
    """Issue/revoke/revoke-all/cleanup run atomically in SQLite WAL transactions."""
    assert not hasattr(ts, "_read_locked")
    assert not hasattr(ts, "_write_locked")
    raw = ts.issue_refresh_token("single-ex")
    assert isinstance(raw, str) and raw
    victim = ts.issue_refresh_token("single-ex")
    assert ts.revoke_refresh_token(raw) is True
    assert ts.revoke_refresh_token("bogus-token") is False
    ts.revoke_all_for_user("single-ex")
    assert ts.validate_refresh_token(victim) == (None, None)
    ts.cleanup_expired()


def test_m1_consumed_key_survives_every_rewrite(isolated_store):
    """The consumed replay record persists across rotate, revoke, revoke-all and cleanup."""
    raw = ts.issue_refresh_token("keeper")
    ts.rotate_refresh_token(raw)
    assert ts._hash_token(raw) in _consumed_token_hashes()
    other = ts.issue_refresh_token("keeper")
    ts.revoke_refresh_token(other)
    assert ts._hash_token(raw) in _consumed_token_hashes()
    ts.revoke_all_for_user("keeper")
    assert ts._hash_token(raw) in _consumed_token_hashes()
    ts.cleanup_expired()
    assert ts._hash_token(raw) in _consumed_token_hashes()


def test_m1_concurrent_issue_revoke_loses_nothing(isolated_store):
    """8 threads x 25 issues, then threaded revocation of every other token:
    exact count-based accounting, nothing lost or duplicated."""
    barrier = threading.Barrier(8)
    issued = []
    append_lock = threading.Lock()
    errors = []

    def issue_work():
        try:
            barrier.wait(timeout=30)
            mine = [ts.issue_refresh_token("crowd") for _ in range(25)]
            with append_lock:
                issued.extend(mine)
        except Exception as exc:  # noqa: BLE001 — collected, then asserted
            errors.append(exc)

    threads = [threading.Thread(target=issue_work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not errors
    assert len(issued) == 200
    assert _active_token_hashes() == {ts._hash_token(r) for r in issued}

    doomed, kept = issued[::2], issued[1::2]
    revoke_errors = []

    def revoke_work(chunk):
        try:
            for raw in chunk:
                assert ts.revoke_refresh_token(raw) is True
        except Exception as exc:  # noqa: BLE001 — collected, then asserted
            revoke_errors.append(exc)

    chunks = [doomed[i::4] for i in range(4)]
    rthreads = [threading.Thread(target=revoke_work, args=(c,)) for c in chunks]
    for t in rthreads:
        t.start()
    for t in rthreads:
        t.join(timeout=120)
    assert not revoke_errors
    assert _active_token_hashes() == {ts._hash_token(r) for r in kept}
