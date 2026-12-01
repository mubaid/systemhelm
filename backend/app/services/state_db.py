"""Shared WAL-mode SQLite state store for multi-worker SystemHelm.

Replaces the process-local dicts and non-atomic JSON files (`mfa.json`,
`refresh_tokens.json`, `rate-limiter.json`, and terminal `_TICKETS`) with a
single local SQLite database configured with:
- ``journal_mode=WAL`` for concurrent multi-worker readers and serialized writers
- ``synchronous=NORMAL`` for crash-safe durability under WAL
- ``busy_timeout=30000`` so writers wait cleanly across Gunicorn workers
- ``BEGIN IMMEDIATE`` transactions for atomic read-modify-write operations

On first initialization of a database, any legacy `refresh_tokens.json` or
`mfa.json` in the same state directory is imported once if the corresponding
table is empty so upgrades preserve active sessions and 2FA enrollments.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from backend.app.services.observability import emit_event, metrics

_DEFAULT_PROD_DIR = "/var/lib/systemhelm"
_DEFAULT_TEST_DIR = "/tmp/systemhelm-test-state"

# Optional override for tests (monkeypatch `state_db.DB_PATH` or set SYSTEMHELM_STATE_DIR).
DB_PATH: str | None = None

_init_lock = threading.Lock()
_initialized_paths: set[str] = set()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_hash TEXT PRIMARY KEY,
    sub TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    absolute_expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_sub ON refresh_tokens(sub);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_expires ON refresh_tokens(expires_at);

CREATE TABLE IF NOT EXISTS consumed_refresh_tokens (
    token_hash TEXT PRIMARY KEY,
    sub TEXT NOT NULL,
    consumed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_consumed_refresh_at ON consumed_refresh_tokens(consumed_at);

CREATE TABLE IF NOT EXISTS mfa_users (
    username TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    secret TEXT,
    pending_secret TEXT,
    pending_at REAL,
    created_at REAL,
    last_counter INTEGER NOT NULL DEFAULT -1,
    recovery_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS rate_limit_hits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bucket_key TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_limit_key_ts ON rate_limit_hits(bucket_key, ts);
CREATE INDEX IF NOT EXISTS idx_rate_limit_ts ON rate_limit_hits(ts);

CREATE TABLE IF NOT EXISTS terminal_tickets (
    ticket TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_terminal_tickets_exp ON terminal_tickets(expires_at);

CREATE TABLE IF NOT EXISTS terminal_sessions (
    username TEXT PRIMARY KEY,
    pid INTEGER NOT NULL,
    worker_pid INTEGER NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS stream_slots (
    slot_id TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    worker_pid INTEGER NOT NULL,
    acquired_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stream_slots_user ON stream_slots(username);

CREATE TABLE IF NOT EXISTS background_jobs (
    job_id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    pid INTEGER,
    status TEXT NOT NULL,
    started_at REAL NOT NULL,
    heartbeat_at REAL NOT NULL,
    finished_at REAL,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_background_jobs_status ON background_jobs(status);

CREATE TABLE IF NOT EXISTS metrics_counters (
    name TEXT PRIMARY KEY,
    value REAL NOT NULL DEFAULT 0
);
"""


def get_state_dir() -> str:
    if DB_PATH:
        return os.path.dirname(DB_PATH) or "."
    if os.environ.get("SYSTEMHELM_ENV") == "test":
        return os.environ.get("SYSTEMHELM_STATE_DIR", _DEFAULT_TEST_DIR)
    return os.environ.get("SYSTEMHELM_STATE_DIR", _DEFAULT_PROD_DIR)


def get_db_path() -> str:
    if DB_PATH:
        return DB_PATH
    return os.path.join(get_state_dir(), "state.db")


def _open_raw(path: str) -> sqlite3.Connection:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    is_new = not os.path.exists(path)
    conn = sqlite3.connect(path, timeout=30.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    if is_new:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return conn


def _migrate_legacy_json(conn: sqlite3.Connection, state_dir: str) -> None:
    """Import legacy refresh_tokens.json / mfa.json once if tables are empty."""
    # Migrate refresh_tokens.json
    rt_path = os.path.join(state_dir, "refresh_tokens.json")
    if os.path.isfile(rt_path):
        row = conn.execute("SELECT COUNT(*) AS c FROM refresh_tokens").fetchone()
        if row and row["c"] == 0:
            try:
                with open(rt_path, "r") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        now = time.time()
                        consumed = data.get("consumed")
                        if isinstance(consumed, dict):
                            for h, rec in consumed.items():
                                if isinstance(rec, dict):
                                    conn.execute(
                                        "INSERT OR IGNORE INTO consumed_refresh_tokens "
                                        "(token_hash, sub, consumed_at) VALUES (?, ?, ?)",
                                        (h, rec.get("sub", "?"), float(rec.get("consumed_at", now))),
                                    )
                        for k, v in data.items():
                            if k == "consumed" or not isinstance(v, dict):
                                continue
                            if v.get("expires_at", 0) > now and "sub" in v:
                                created = float(v.get("created_at", now))
                                exp = float(v["expires_at"])
                                abs_exp = float(v.get("absolute_expires_at", exp))
                                conn.execute(
                                    "INSERT OR IGNORE INTO refresh_tokens "
                                    "(token_hash, sub, created_at, expires_at, absolute_expires_at) "
                                    "VALUES (?, ?, ?, ?, ?)",
                                    (k, v["sub"], created, exp, abs_exp),
                                )
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise
                    try:
                        os.replace(rt_path, rt_path + ".migrated")
                    except OSError:
                        pass
            except (OSError, json.JSONDecodeError, sqlite3.Error) as exc:
                metrics.record_state_error("state_db_migration")
                emit_event("state_db_migration_failed", level="WARNING", file=rt_path, error=str(exc))

    # Migrate mfa.json
    mfa_path = os.path.join(state_dir, "mfa.json")
    if os.path.isfile(mfa_path):
        row = conn.execute("SELECT COUNT(*) AS c FROM mfa_users").fetchone()
        if row and row["c"] == 0:
            try:
                with open(mfa_path, "r") as f:
                    data = json.load(f)
                users = data.get("users") if isinstance(data, dict) else None
                if isinstance(users, dict) and users:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        for username, entry in users.items():
                            if not isinstance(entry, dict):
                                continue
                            conn.execute(
                                "INSERT OR IGNORE INTO mfa_users "
                                "(username, enabled, secret, pending_secret, pending_at, "
                                "created_at, last_counter, recovery_json) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (
                                    username,
                                    1 if entry.get("enabled") else 0,
                                    entry.get("secret"),
                                    entry.get("pending_secret"),
                                    entry.get("pending_at"),
                                    entry.get("created_at"),
                                    int(entry.get("last_counter", -1)),
                                    json.dumps(entry.get("recovery") or {}),
                                ),
                            )
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        raise
                    try:
                        os.replace(mfa_path, mfa_path + ".migrated")
                    except OSError:
                        pass
            except (OSError, json.JSONDecodeError, sqlite3.Error) as exc:
                metrics.record_state_error("state_db_migration")
                emit_event("state_db_migration_failed", level="WARNING", file=mfa_path, error=str(exc))


def ensure_initialized(db_path: str | None = None) -> str:
    path = db_path or get_db_path()
    if path in _initialized_paths and os.path.exists(path):
        return path
    with _init_lock:
        if path in _initialized_paths and os.path.exists(path):
            return path
        conn = _open_raw(path)
        try:
            conn.executescript(_SCHEMA_SQL)
            # executescript resets isolation state; re-ensure WAL pragma
            conn.execute("PRAGMA journal_mode = WAL")
            _migrate_legacy_json(conn, os.path.dirname(path) or ".")
            _initialized_paths.add(path)
        finally:
            conn.close()
    return path


@contextmanager
def read_conn(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Open a read-only-intent SQLite connection (no write lock acquired)."""
    path = ensure_initialized(db_path)
    conn = _open_raw(path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def write_tx(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Open an atomic ``BEGIN IMMEDIATE`` SQLite write transaction."""
    path = ensure_initialized(db_path)
    conn = _open_raw(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    finally:
        conn.close()


def health_check(db_path: str | None = None) -> dict:
    """Verify state-dir writability and SQLite WAL integrity for /api/health."""
    path = db_path or get_db_path()
    state_dir = os.path.dirname(path) or "."
    result = {
        "db_ok": False,
        "journal_mode": None,
        "state_dir_writable": False,
        "error": None,
    }
    try:
        os.makedirs(state_dir, exist_ok=True)
        # Probe writability via atomic temp-file create + unlink.
        probe_path = os.path.join(state_dir, f".health-probe-{os.getpid()}-{threading.get_ident()}")
        fd = os.open(probe_path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            os.write(fd, b"ok")
        finally:
            os.close(fd)
        os.unlink(probe_path)
        result["state_dir_writable"] = True
    except OSError as exc:
        result["error"] = f"state_dir not writable: {exc}"
        return result

    try:
        with read_conn(path) as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            check = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
            result["journal_mode"] = str(mode).lower()
            result["db_ok"] = check == "ok"
            if not result["db_ok"]:
                result["error"] = f"sqlite quick_check failed: {check}"
    except (sqlite3.Error, OSError) as exc:
        result["error"] = f"state_db error: {exc}"
    return result
