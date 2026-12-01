"""Gate 3a (PLAN S6): atomic refresh rotation with persisted replay tracking
backed by shared WAL-mode SQLite (`state_db`)."""

import threading
import time

import pytest

from backend.app.services import state_db
from backend.app.services import token_store as ts


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setenv("SYSTEMHELM_ENV", "test")
    monkeypatch.setenv("SYSTEMHELM_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(state_db, "DB_PATH", str(tmp_path / "state.db"))
    state_db.ensure_initialized()
    return tmp_path


def _active_entries() -> dict[str, dict]:
    with state_db.read_conn() as conn:
        rows = conn.execute(
            "SELECT token_hash, sub, created_at, expires_at, absolute_expires_at "
            "FROM refresh_tokens"
        ).fetchall()
    return {r["token_hash"]: dict(r) for r in rows}


def _consumed_entries() -> dict[str, dict]:
    with state_db.read_conn() as conn:
        rows = conn.execute(
            "SELECT token_hash, sub, consumed_at FROM consumed_refresh_tokens"
        ).fetchall()
    return {r["token_hash"]: dict(r) for r in rows}


def _set_entry_expiry(raw: str, expires_at: float, absolute_expires_at: float):
    with state_db.write_tx() as conn:
        conn.execute(
            "UPDATE refresh_tokens SET expires_at = ?, absolute_expires_at = ? "
            "WHERE token_hash = ?",
            (expires_at, absolute_expires_at, ts._hash_token(raw)),
        )


def test_concurrent_validate_single_winner(isolated_store):
    """Two concurrent validate calls on the same token: exactly one wins."""
    raw = ts.issue_refresh_token("racer")
    barrier = threading.Barrier(2)
    results = [None, None]

    def attempt(i):
        barrier.wait(timeout=10)
        results[i] = ts.validate_refresh_token(raw)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert all(r is not None for r in results)
    winners = [r for r in results if r[0] is not None]
    losers = [r for r in results if r == (None, None)]
    assert len(winners) == 1
    assert len(losers) == 1
    assert winners[0][0] == "racer"


def test_replay_rejected_after_restart(isolated_store, caplog):
    """Replay detection survives process restart via the persisted SQLite record."""
    raw = ts.issue_refresh_token("restartuser")
    user, _ = ts.validate_refresh_token(raw)
    assert user == "restartuser"

    assert ts._hash_token(raw) in _consumed_entries()

    with caplog.at_level("WARNING", logger="systemhelm.audit"):
        user2, absolute2 = ts.validate_refresh_token(raw)
    assert (user2, absolute2) == (None, None)
    assert _active_entries() == {}
    assert any("replay" in rec.message.lower() for rec in caplog.records)


def test_rotation_preserves_absolute_ceiling(isolated_store):
    """login -> refresh -> refresh carries the original absolute ceiling."""
    raw0 = ts.issue_refresh_token("rotuser")
    original_absolute = _active_entries()[ts._hash_token(raw0)]["absolute_expires_at"]

    user1, raw1, carried1 = ts.rotate_refresh_token(raw0)
    assert user1 == "rotuser"
    assert carried1 == original_absolute
    assert _active_entries()[ts._hash_token(raw1)]["absolute_expires_at"] == original_absolute

    user2, raw2, carried2 = ts.rotate_refresh_token(raw1)
    assert user2 == "rotuser"
    assert carried2 == original_absolute
    assert _active_entries()[ts._hash_token(raw2)]["absolute_expires_at"] == original_absolute

    assert ts.validate_refresh_token(raw0) == (None, None)
    assert ts.rotate_refresh_token(raw1) == (None, None, None)


def test_idle_and_absolute_expiry_enforced(isolated_store):
    """Expired idle window / past absolute ceiling both reject (no rotation)."""
    idle_raw = ts.issue_refresh_token("idleuser")
    _set_entry_expiry(idle_raw, time.time() - 10, time.time() + 100000)
    assert ts.validate_refresh_token(idle_raw) == (None, None)

    abs_raw = ts.issue_refresh_token("absuser")
    _set_entry_expiry(abs_raw, time.time() + 100000, time.time() - 10)
    assert ts.validate_refresh_token(abs_raw) == (None, None)
    assert ts.rotate_refresh_token(abs_raw) == (None, None, None)


def test_replay_does_not_revoke_other_tokens(isolated_store):
    """Replay rejects + logs, keeping the user's other sessions alive."""
    old = ts.issue_refresh_token("victim")
    other = ts.issue_refresh_token("victim")
    user, _, _ = ts.rotate_refresh_token(old)
    assert user == "victim"

    assert ts.rotate_refresh_token(old) == (None, None, None)
    assert ts.validate_refresh_token(other)[0] == "victim"
