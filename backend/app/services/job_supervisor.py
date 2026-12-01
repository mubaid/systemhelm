"""Background-job supervision, heartbeats, and dead-letter watchdog.

Tracks long-running operations (`apt_upgrade`, `docker_pull`, `self_upgrade`)
in `state_db.background_jobs` so any Gunicorn worker can inspect job health,
detect stalled or abnormally terminated processes, emit structured alerts,
and increment failure/dead-letter counters.
"""

from __future__ import annotations

import os
import sqlite3
import time
import uuid
from typing import Any

from backend.app.services import state_db
from backend.app.services.observability import emit_event, metrics

DEFAULT_STALE_HEARTBEAT_SECONDS = 600.0
_MAX_RETAINED_JOBS = 100


def _pid_alive(pid: int | None) -> bool:
    if pid is None or pid <= 0:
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


def start_job(job_type: str, pid: int | None = None, detail: str = "") -> str:
    """Register a running background job and emit a structured start event."""
    job_id = uuid.uuid4().hex
    now = time.time()
    try:
        with state_db.write_tx() as conn:
            conn.execute(
                "INSERT INTO background_jobs "
                "(job_id, job_type, pid, status, started_at, heartbeat_at, finished_at, detail) "
                "VALUES (?, ?, ?, 'running', ?, ?, NULL, ?)",
                (job_id, job_type, pid, now, now, detail[:500]),
            )
            # Keep table bounded by pruning oldest finished jobs.
            conn.execute(
                "DELETE FROM background_jobs WHERE job_id IN ("
                "  SELECT job_id FROM background_jobs WHERE status != 'running' "
                "  ORDER BY started_at DESC LIMIT -1 OFFSET ?"
                ")",
                (_MAX_RETAINED_JOBS,),
            )
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("job_supervisor")
        emit_event("job_supervisor_error", level="ERROR", op="start", job_type=job_type, error=str(exc))
    emit_event("job_started", job_id=job_id, job_type=job_type, pid=pid, detail=detail[:200])
    return job_id


def heartbeat_job(job_id: str, detail: str | None = None, pid: int | None = None) -> None:
    """Refresh a running job's heartbeat timestamp."""
    if not job_id:
        return
    now = time.time()
    try:
        with state_db.write_tx() as conn:
            if detail is not None and pid is not None:
                conn.execute(
                    "UPDATE background_jobs SET heartbeat_at = ?, detail = ?, pid = ? "
                    "WHERE job_id = ? AND status = 'running'",
                    (now, detail[:500], pid, job_id),
                )
            elif detail is not None:
                conn.execute(
                    "UPDATE background_jobs SET heartbeat_at = ?, detail = ? "
                    "WHERE job_id = ? AND status = 'running'",
                    (now, detail[:500], job_id),
                )
            elif pid is not None:
                conn.execute(
                    "UPDATE background_jobs SET heartbeat_at = ?, pid = ? "
                    "WHERE job_id = ? AND status = 'running'",
                    (now, pid, job_id),
                )
            else:
                conn.execute(
                    "UPDATE background_jobs SET heartbeat_at = ? "
                    "WHERE job_id = ? AND status = 'running'",
                    (now, job_id),
                )
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("job_supervisor")
        emit_event("job_supervisor_error", level="ERROR", op="heartbeat", job_id=job_id, error=str(exc))


def finish_job(job_id: str, status: str = "ok", detail: str = "") -> None:
    """Mark a job terminal (`ok`, `failed`, `timeout`, `dead_letter`)."""
    if not job_id:
        return
    now = time.time()
    job_type = "unknown"
    try:
        with state_db.write_tx() as conn:
            row = conn.execute(
                "SELECT job_type FROM background_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if row is not None:
                job_type = str(row["job_type"])
            conn.execute(
                "UPDATE background_jobs SET status = ?, heartbeat_at = ?, finished_at = ?, detail = ? "
                "WHERE job_id = ?",
                (status, now, now, detail[:500], job_id),
            )
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("job_supervisor")
        emit_event("job_supervisor_error", level="ERROR", op="finish", job_id=job_id, error=str(exc))

    if status in ("failed", "timeout", "dead_letter"):
        metrics.record_job_event(status)
        if status == "timeout":
            metrics.record_subprocess_timeout(job_type)
        emit_event(
            f"job_{status}",
            level="ERROR",
            job_id=job_id,
            job_type=job_type,
            detail=detail[:300],
        )
    else:
        emit_event("job_finished", job_id=job_id, job_type=job_type, status=status, detail=detail[:200])


def check_stale_jobs(max_idle_seconds: float = DEFAULT_STALE_HEARTBEAT_SECONDS) -> list[dict[str, Any]]:
    """Watchdog sweep: detect running jobs whose PID died unexpectedly or
    whose heartbeat went stale, transitioning them to `dead_letter`."""
    now = time.time()
    dead_letters: list[dict[str, Any]] = []
    try:
        with state_db.write_tx() as conn:
            rows = conn.execute(
                "SELECT job_id, job_type, pid, started_at, heartbeat_at, detail "
                "FROM background_jobs WHERE status = 'running'"
            ).fetchall()
            for r in rows:
                pid = r["pid"]
                idle = now - float(r["heartbeat_at"])
                reason = ""
                if pid is not None and not _pid_alive(int(pid)):
                    reason = f"process PID {pid} exited abnormally without finalizing"
                elif idle > max_idle_seconds:
                    reason = f"heartbeat stale for {int(idle)}s (limit {int(max_idle_seconds)}s)"
                if reason:
                    conn.execute(
                        "UPDATE background_jobs SET status = 'dead_letter', finished_at = ?, detail = ? "
                        "WHERE job_id = ?",
                        (now, reason, r["job_id"]),
                    )
                    dead_letters.append({
                        "job_id": r["job_id"],
                        "job_type": r["job_type"],
                        "pid": pid,
                        "reason": reason,
                    })
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("job_supervisor")
        emit_event("job_supervisor_error", level="ERROR", op="check_stale", error=str(exc))
        return []

    for dl in dead_letters:
        metrics.record_job_event("dead_letter")
        emit_event(
            "job_dead_letter",
            level="ERROR",
            job_id=dl["job_id"],
            job_type=dl["job_type"],
            pid=dl["pid"],
            reason=dl["reason"],
        )
    return dead_letters


def list_recent_jobs(limit: int = 20) -> list[dict[str, Any]]:
    try:
        with state_db.read_conn() as conn:
            rows = conn.execute(
                "SELECT job_id, job_type, pid, status, started_at, heartbeat_at, finished_at, detail "
                "FROM background_jobs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
    except (OSError, sqlite3.Error):
        return []
