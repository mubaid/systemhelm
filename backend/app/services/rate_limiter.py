"""Cross-worker sliding-window rate limiter backed by WAL-mode SQLite.

Eliminates multi-worker split-brain, non-atomic JSON overwrites, and unbounded
in-memory bucket growth by storing hits in `state_db.rate_limit_hits` with
automatic TTL eviction.
"""

from __future__ import annotations

import sqlite3
import threading
import time

from backend.app.services import state_db
from backend.app.services.observability import emit_event, metrics

RATE_LIMITS = {
    "DELETE": {"max_requests": 10, "window_seconds": 60},
    "POST:/api/power": {"max_requests": 3, "window_seconds": 120},
    "POST:/api/apt/upgrade": {"max_requests": 5, "window_seconds": 300},
    "POST:/api/docker": {"max_requests": 15, "window_seconds": 60},
    "POST:/api/users": {"max_requests": 5, "window_seconds": 60},
    "POST:/api/files/upload": {"max_requests": 30, "window_seconds": 60},
    "POST:/api/files/archive": {"max_requests": 10, "window_seconds": 60},
    "POST:/api/files/extract": {"max_requests": 10, "window_seconds": 60},
    "POST:/api/files/zip/check": {"max_requests": 20, "window_seconds": 60},
    "GET:/api/files/download-zip": {"max_requests": 10, "window_seconds": 60},
    "POST:/api/firewall": {"max_requests": 10, "window_seconds": 60},
    "POST:/api/auth/login": {"max_requests": 5, "window_seconds": 300},
    "POST:/api/auth/mfa/verify": {"max_requests": 5, "window_seconds": 300},
    "POST:/api/deb/install": {"max_requests": 5, "window_seconds": 300},
    "POST:/api/scripts": {"max_requests": 10, "window_seconds": 60},
}

LOGIN_ROUTE_SUFFIX = "POST:/api/auth/login"
MFA_VERIFY_ROUTE_SUFFIX = "POST:/api/auth/mfa/verify"
CREDENTIAL_ROUTE_SUFFIXES = (LOGIN_ROUTE_SUFFIX, MFA_VERIFY_ROUTE_SUFFIX)
IP_CREDENTIAL_RATE_LIMIT = {"max_requests": 30, "window_seconds": 300}

_MAX_WINDOW_SECONDS = max(
    [cfg["window_seconds"] for cfg in RATE_LIMITS.values()]
    + [IP_CREDENTIAL_RATE_LIMIT["window_seconds"]]
)
_GLOBAL_SWEEP_INTERVAL = 60.0
_last_global_sweep = 0.0
_sweep_lock = threading.Lock()


class _SqliteBucketsProxy:
    """Thin compatibility proxy for tests calling ``rl._buckets.clear()``."""

    def clear(self) -> None:
        with state_db.write_tx() as conn:
            conn.execute("DELETE FROM rate_limit_hits")

    def __len__(self) -> int:
        with state_db.read_conn() as conn:
            row = conn.execute(
                "SELECT COUNT(DISTINCT bucket_key) AS c FROM rate_limit_hits"
            ).fetchone()
            return int(row["c"]) if row else 0


_buckets = _SqliteBucketsProxy()


def _config_for_key(key: str) -> dict | None:
    for suffix in CREDENTIAL_ROUTE_SUFFIXES:
        if key.endswith(suffix):
            if key.startswith("ip:"):
                return IP_CREDENTIAL_RATE_LIMIT
            return RATE_LIMITS[suffix]
    if key.startswith("user:"):
        parts = key.split(":", 2)
        if len(parts) == 3:
            return RATE_LIMITS.get(parts[2])
    return RATE_LIMITS.get(key)


def _should_global_sweep(now: float) -> bool:
    global _last_global_sweep
    with _sweep_lock:
        if now - _last_global_sweep >= _GLOBAL_SWEEP_INTERVAL:
            _last_global_sweep = now
            return True
    return False


def check_rate_limit(key: str) -> tuple[bool, dict]:
    """Atomically check and record a hit for *key* in shared SQLite state."""
    config = _config_for_key(key)
    if not config:
        return True, {}
    now = time.time()
    window = config["window_seconds"]
    max_req = config["max_requests"]
    cutoff = now - window
    do_global_sweep = _should_global_sweep(now)

    try:
        with state_db.write_tx() as conn:
            if do_global_sweep:
                conn.execute(
                    "DELETE FROM rate_limit_hits WHERE ts <= ?",
                    (now - _MAX_WINDOW_SECONDS,),
                )
            else:
                conn.execute(
                    "DELETE FROM rate_limit_hits WHERE bucket_key = ? AND ts <= ?",
                    (key, cutoff),
                )
            row = conn.execute(
                "SELECT COUNT(*) AS cnt, MIN(ts) AS oldest "
                "FROM rate_limit_hits WHERE bucket_key = ? AND ts > ?",
                (key, cutoff),
            ).fetchone()
            cnt = int(row["cnt"]) if row else 0
            if cnt >= max_req:
                oldest = float(row["oldest"]) if row and row["oldest"] is not None else now
                retry_after = int(window - (now - oldest)) + 1
                return False, {"retry_after": max(retry_after, 1)}
            conn.execute(
                "INSERT INTO rate_limit_hits (bucket_key, ts) VALUES (?, ?)",
                (key, now),
            )
            return True, {}
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("rate_limiter")
        emit_event("rate_limiter_error", level="ERROR", key=key, error=str(exc))
        raise
