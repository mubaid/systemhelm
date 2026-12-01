"""Gate 2c (PLAN.md S3, S4, B6, B9): file-manager jail containment & privilege races.

Direct service-level tests. Identity syscalls are faked via an autouse
fixture (``pwd.getpwnam``/``grp.getgrall``/``os.seteuid`` family become
no-ops returning the current UID/GID), so service functions run against
real tmp dirs without privilege changes. Browse root is overridden per
test via monkeypatch of ``app_settings.file_browse_root``.

TDD status: tests 1-7 FAIL before the fix and PASS after it. Tests 2 and
5 each contain a classic sub-case that was already blocked pre-fix (kept
to document existing containment); the test as a whole still fails red
via the sibling-prefix variant that defeats ``str.startswith``. Test 8
is a concurrency smoke test that passes pre- and post-fix — it documents
the EUID lock, not a proof of atomicity.
"""

import concurrent.futures
import grp
import os
import pwd
import stat
import zipfile
from types import SimpleNamespace

import pytest

from backend.app.schemas import settings as app_settings
from backend.app.services.file_manager import (
    _run_as_user,
    _safe_path,
    change_permissions,
    extract_archive,
    rename_item,
)


@pytest.fixture(autouse=True)
def _fake_identity(monkeypatch):
    """Neutralize privilege switching: run service code as the current user."""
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


# 1. Sibling-prefix jail escape: "/home2/evil".startswith("/home") is True.
def test_safe_path_rejects_sibling_prefix(monkeypatch):
    _jail(monkeypatch, "/home")
    with pytest.raises(PermissionError):
        _safe_path("/home2/evil")


# 2. Dot-dot traversal escaping the browse root.
def test_safe_path_rejects_dotdot_traversal(monkeypatch):
    _jail(monkeypatch, "/home")
    # Classic traversal (already blocked pre-fix; documents containment).
    with pytest.raises(PermissionError):
        _safe_path("/home/sub/../../etc/passwd")
    # Sibling-prefix traversal defeats str.startswith (red pre-fix).
    with pytest.raises(PermissionError):
        _safe_path("/home/sub/../../home2/evil")


# 3. rename to ".." must be rejected before building the destination.
def test_rename_rejects_dotdot(tmp_path, monkeypatch):
    _jail(monkeypatch, tmp_path)
    src = tmp_path / "f"
    src.write_text("x")
    result = rename_item(str(src), "..", "testuser")
    assert result["status"] == "error"
    assert "Invalid" in result["message"]
    assert src.exists()


# 4. rename with a path separator must be rejected.
def test_rename_rejects_separators(tmp_path, monkeypatch):
    _jail(monkeypatch, tmp_path)
    src = tmp_path / "f"
    src.write_text("x")
    result = rename_item(str(src), "a/b", "testuser")
    assert result["status"] == "error"
    assert "Invalid" in result["message"]
    assert src.exists()


# 5. Zip-slip: traversal members must not extract outside dest.
def test_zip_slip_blocked(tmp_path, monkeypatch):
    _jail(monkeypatch, tmp_path)
    dest = tmp_path / "dest"
    dest.mkdir()

    classic = tmp_path / "classic.zip"
    with zipfile.ZipFile(str(classic), "w") as zf:
        zf.writestr("../../evil.txt", "pwn")
    result = extract_archive(str(classic), str(dest), "testuser")
    assert result["status"] == "error"
    assert not (dest / "../../evil.txt").resolve().exists()

    # Sibling-prefix traversal defeats str.startswith (red pre-fix):
    # dest=<tmp>/dest, member resolves to <tmp>/dest_sibling/evil2.txt.
    tricky = tmp_path / "tricky.zip"
    with zipfile.ZipFile(str(tricky), "w") as zf:
        zf.writestr("../dest_sibling/evil2.txt", "pwn")
    result = extract_archive(str(tricky), str(dest), "testuser")
    assert result["status"] == "error"
    assert not (tmp_path / "dest_sibling" / "evil2.txt").exists()


# 6. Zip symlink member pointing outside dest must be rejected.
def test_zip_symlink_blocked(tmp_path, monkeypatch):
    _jail(monkeypatch, tmp_path)
    dest = tmp_path / "dest"
    dest.mkdir()
    archive = tmp_path / "link.zip"
    info = zipfile.ZipInfo("evillink")
    info.create_system = 3  # Unix: external_attr holds the mode bits
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(str(archive), "w") as zf:
        zf.writestr(info, "/etc/passwd")
    result = extract_archive(str(archive), str(dest), "testuser")
    assert result["status"] == "error"
    assert not os.path.lexists(dest / "evillink")


# 7. change_permissions must refuse setuid/setgid/sticky bits (S4).
def test_change_permissions_rejects_special_bits(tmp_path, monkeypatch):
    _jail(monkeypatch, tmp_path)
    target = tmp_path / "f"
    target.write_text("x")
    result = change_permissions(str(target), "4755", "testuser")
    assert result["status"] == "error"
    assert stat.S_IMODE(os.stat(str(target)).st_mode) & 0o7000 == 0
    # Over-long modes are rejected too.
    assert change_permissions(str(target), "06444", "testuser")["status"] == "error"
    # Plain modes still work.
    assert change_permissions(str(target), "0755", "testuser")["status"] == "ok"


# 8. Concurrency smoke: parallel _run_as_user ops across two identities
# complete without exception. Documents the EUID lock (S3); not a proof
# of atomicity. Passes pre- and post-fix.
def test_euid_switch_concurrency_smoke(monkeypatch):
    idents = {"alice": (10111, 10111), "bob": (10222, 10222)}
    seen = []
    monkeypatch.setattr(
        pwd, "getpwnam",
        lambda username: SimpleNamespace(
            pw_uid=idents[username][0], pw_gid=idents[username][1]
        ),
    )

    def _op(user, i):
        return _run_as_user(user, lambda v: (user, v), i)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(_op, "alice" if i % 2 == 0 else "bob", i)
            for i in range(20)
        ]
        for i, fut in enumerate(futures):
            user, v = fut.result(timeout=30)
            assert v == i
            seen.append(user)
    assert sorted(seen) == sorted(
        ["alice" if i % 2 == 0 else "bob" for i in range(20)]
    )


# 2c-review finding 3: a source path escaping the jail must return the
# same error-dict shape as a bad destination (not raise to a 500).
def test_rename_source_escape_returns_error(tmp_path, monkeypatch):
    _jail(monkeypatch, tmp_path)
    result = rename_item("/etc/passwd", "ok-name", "testuser")
    assert result["status"] == "error"


# 2c-review finding 2: the write loop re-checks containment per member, so
# a dest-symlink swap between pre-scan and write is still caught. The swap
# is triggered deterministically inside ZipFile.open (i.e. after the
# pre-scan has passed and during the first member's write).
def test_zip_write_loop_rechecks_containment(tmp_path, monkeypatch):
    import threading as _threading

    _jail(monkeypatch, tmp_path)
    dest = tmp_path / "dest"
    inner = dest / "inner"
    inner.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = dest / "link"
    link.symlink_to(inner)  # good at pre-scan time

    archive = tmp_path / "swap.zip"
    with zipfile.ZipFile(str(archive), "w") as zf:
        zf.writestr("link/first.txt", "ok")
        zf.writestr("link/evil.txt", "pwn")

    import zipfile as _zf

    orig_open = _zf.ZipFile.open
    swapped = _threading.Event()

    def _swapping_open(self, *args, **kwargs):
        if not swapped.is_set():
            swapped.set()
            link.unlink()
            link.symlink_to(outside)  # hostile swap mid-extraction
        return orig_open(self, *args, **kwargs)

    monkeypatch.setattr(_zf.ZipFile, "open", _swapping_open)
    result = extract_archive(str(archive), str(dest), "testuser")
    assert swapped.is_set()
    assert result["status"] == "error"
    assert not (outside / "evil.txt").exists()


# 2c-review finding 1: the old-identity snapshot must happen inside the
# EUID lock. Thread A holds the switched identity while thread B enters;
# with the snapshot outside the lock, B captures A's UID/GID and restores
# the wrong identity (final process state != original).
def test_euid_snapshot_inside_lock(monkeypatch):
    import threading as _threading
    import time as _time

    state = {"euid": 0, "egid": 0, "groups": [0]}
    idents = {"alice": (1111, 1111), "bob": (2222, 2222)}
    monkeypatch.setattr(pwd, "getpwnam",
                        lambda u: SimpleNamespace(pw_uid=idents[u][0], pw_gid=idents[u][1]))
    monkeypatch.setattr(os, "geteuid", lambda: state["euid"])
    monkeypatch.setattr(os, "getegid", lambda: state["egid"])
    monkeypatch.setattr(os, "getgroups", lambda: list(state["groups"]))
    monkeypatch.setattr(os, "seteuid", lambda uid: state.update(euid=uid))
    monkeypatch.setattr(os, "setegid", lambda gid: state.update(egid=gid))
    monkeypatch.setattr(os, "setgroups", lambda groups: state.update(groups=list(groups)))

    entered = _threading.Event()
    release = _threading.Event()

    def _blocking():
        entered.set()
        assert release.wait(timeout=30)
        return "a"

    results = {}
    t_a = _threading.Thread(target=lambda: results.update(a=_run_as_user("alice", _blocking)))
    t_a.start()
    assert entered.wait(timeout=30)
    t_b = _threading.Thread(target=lambda: results.update(b=_run_as_user("bob", lambda: "b")))
    t_b.start()
    _time.sleep(0.5)  # let B snapshot while A still holds the switched identity
    release.set()
    t_a.join(timeout=30)
    t_b.join(timeout=30)
    assert results == {"a": "a", "b": "b"}
    assert state == {"euid": 0, "egid": 0, "groups": [0]}
