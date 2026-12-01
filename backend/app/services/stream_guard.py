"""Cross-worker per-user cap on concurrent SSE/data streams.

Backed by `state_db.stream_slots` so all Gunicorn workers enforce the exact
`MAX_STREAMS_PER_USER` (3) ceiling globally rather than multiplying it by the
worker count. Stale slots left behind by crashed/restarted workers are pruned
automatically via PID liveness checks (`os.kill(worker_pid, 0)`).
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator

from backend.app.services import state_db
from backend.app.services.observability import emit_event, metrics

MAX_STREAMS_PER_USER = 3
_SLOT_MAX_AGE_SECONDS = 7200.0  # Safety ceiling for orphaned rows

_lock = threading.Lock()
# Retained for backward-compat introspection; authoritative state is SQLite.
_counts: dict[str, int] = {}


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _prune_stale_slots_tx(conn: sqlite3.Connection, now: float) -> None:
    conn.execute("DELETE FROM stream_slots WHERE acquired_at < ?", (now - _SLOT_MAX_AGE_SECONDS,))
    rows = conn.execute("SELECT DISTINCT worker_pid FROM stream_slots").fetchall()
    dead_pids = [int(r["worker_pid"]) for r in rows if not _pid_alive(int(r["worker_pid"]))]
    for dpid in dead_pids:
        conn.execute("DELETE FROM stream_slots WHERE worker_pid = ?", (dpid,))


def acquire(user: str) -> bool:
    """Take one stream slot for *user* across all workers; False when capped."""
    now = time.time()
    slot_id = uuid.uuid4().hex
    worker_pid = os.getpid()
    rejected_active: int | None = None
    try:
        with state_db.write_tx() as conn:
            _prune_stale_slots_tx(conn, now)
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM stream_slots WHERE username = ?",
                (user,),
            ).fetchone()
            current = int(row["c"]) if row else 0
            if current >= MAX_STREAMS_PER_USER:
                rejected_active = current
            else:
                conn.execute(
                    "INSERT INTO stream_slots (slot_id, username, worker_pid, acquired_at) "
                    "VALUES (?, ?, ?, ?)",
                    (slot_id, user, worker_pid, now),
                )
                with _lock:
                    _counts[user] = current + 1
                return True
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("stream_guard")
        emit_event("stream_guard_error", level="ERROR", op="acquire", user=user, error=str(exc))
        with _lock:
            current = _counts.get(user, 0)
            if current >= MAX_STREAMS_PER_USER:
                rejected_active = current
            else:
                _counts[user] = current + 1
                return True

    if rejected_active is not None:
        metrics.record_stream_rejection()
        emit_event("stream_guard_rejected", level="WARNING", user=user, active=rejected_active)
        return False
    return True


def release(user: str) -> None:
    """Return one stream slot for *user*; never drops below zero."""
    worker_pid = os.getpid()
    try:
        with state_db.write_tx() as conn:
            # Prefer releasing a slot owned by this worker, else oldest slot for user.
            row = conn.execute(
                "SELECT slot_id FROM stream_slots WHERE username = ? "
                "ORDER BY (worker_pid = ?) DESC, acquired_at ASC LIMIT 1",
                (user, worker_pid),
            ).fetchone()
            if row is not None:
                conn.execute("DELETE FROM stream_slots WHERE slot_id = ?", (row["slot_id"],))
            rem = conn.execute(
                "SELECT COUNT(*) AS c FROM stream_slots WHERE username = ?",
                (user,),
            ).fetchone()
            remaining = int(rem["c"]) if rem else 0
            with _lock:
                if remaining <= 0:
                    _counts.pop(user, None)
                else:
                    _counts[user] = remaining
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("stream_guard")
        emit_event("stream_guard_error", level="ERROR", op="release", user=user, error=str(exc))
        with _lock:
            current = _counts.get(user, 0)
            if current <= 1:
                _counts.pop(user, None)
            else:
                _counts[user] = current - 1


def count(user: str) -> int:
    """Slots currently held by *user* across all workers."""
    try:
        with state_db.read_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM stream_slots WHERE username = ?",
                (user,),
            ).fetchone()
            return int(row["c"]) if row else 0
    except (OSError, sqlite3.Error):
        with _lock:
            return _counts.get(user, 0)


def total_active() -> int:
    """Total open SSE streams across all users and workers."""
    try:
        with state_db.read_conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM stream_slots").fetchone()
            return int(row["c"]) if row else 0
    except (OSError, sqlite3.Error):
        with _lock:
            return sum(_counts.values())


def reset_for_tests(user: str) -> None:
    """Drop all slots for *user* (test helper)."""
    with _lock:
        _counts.pop(user, None)
    try:
        with state_db.write_tx() as conn:
            conn.execute("DELETE FROM stream_slots WHERE username = ?", (user,))
    except (OSError, sqlite3.Error):
        pass


async def guarded_stream(user: str, agen: AsyncIterator[str]):
    """Yield an async stream, releasing the user's slot on completion,
    error, or early close (``aclose`` / disconnect finalization)."""
    try:
        async for item in agen:
            yield item
    finally:
        try:
            await agen.aclose()
        except Exception:
            pass
        release(user)


def guarded_sync_stream(user: str, gen: Iterator[str]):
    """Sync-generator counterpart of :func:`guarded_stream`."""
    try:
        yield from gen
    finally:
        try:
            gen.close()
        except Exception:
            pass
        release(user)
