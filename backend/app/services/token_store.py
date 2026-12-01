"""Refresh token store backed by shared WAL-mode SQLite (state_db).

Provides atomic single-use rotation with persisted replay detection across
Gunicorn workers and process restarts. Write errors are logged and raised
rather than silently returning unpersisted tokens.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import sqlite3
import threading
import time

from backend.app.schemas import settings
from backend.app.services import state_db
from backend.app.services.observability import emit_event, metrics

_audit_log = logging.getLogger("systemhelm.audit")

# Kept for backwards compatibility with callers/tests that import these names.
REFRESH_IDLE_TIMEOUT = settings.refresh_idle_hours * 3600
REFRESH_ABSOLUTE_MAX = settings.refresh_absolute_days * 24 * 3600
CONSUMED_KEY = "consumed"
_USED_TOKEN_TTL = 300  # 5 minutes — keep consumed-token records briefly for replay detection


def _idle_timeout() -> float:
    try:
        return float(settings.refresh_idle_hours) * 3600
    except (TypeError, ValueError):
        return float(REFRESH_IDLE_TIMEOUT)


def _absolute_max() -> float:
    try:
        return float(settings.refresh_absolute_days) * 24 * 3600
    except (TypeError, ValueError):
        return float(REFRESH_ABSOLUTE_MAX)


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _sweep_consumed_tx(conn: sqlite3.Connection, now: float) -> None:
    conn.execute(
        "DELETE FROM consumed_refresh_tokens WHERE consumed_at < ?",
        (now - _USED_TOKEN_TTL,),
    )


def _start_cleanup_worker() -> None:
    def worker() -> None:
        while True:
            time.sleep(3600)
            try:
                cleanup_expired()
            except Exception as exc:
                metrics.record_state_error("token_store")
                emit_event("token_store_cleanup_error", level="ERROR", error=str(exc))

    threading.Thread(target=worker, daemon=True).start()


# Run one startup sweep (best-effort if DB path is not yet configured in import-time tests).
try:
    state_db.ensure_initialized()
except (OSError, sqlite3.Error) as _init_exc:
    metrics.record_state_error("token_store")
    emit_event("token_store_init_error", level="ERROR", error=str(_init_exc))

_start_cleanup_worker()


def generate_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    hashed = _hash_token(raw)
    return raw, hashed


def issue_refresh_token(username: str, absolute_expires_at: float | None = None) -> str:
    """Mint and durably persist a refresh token. Raises on persistence failure."""
    raw, hashed = generate_refresh_token()
    now = time.time()
    if absolute_expires_at is None:
        absolute_expires_at = now + _absolute_max()
    try:
        with state_db.write_tx() as conn:
            _sweep_consumed_tx(conn, now)
            conn.execute(
                "INSERT INTO refresh_tokens "
                "(token_hash, sub, created_at, expires_at, absolute_expires_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (hashed, username, now, now + _idle_timeout(), absolute_expires_at),
            )
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("token_store")
        emit_event("token_store_write_failed", level="ERROR", op="issue", user=username, error=str(exc))
        raise
    return raw


def _consume_issue(raw_token: str, mint_new: bool) -> tuple[str | None, str | None, float | None]:
    """Single atomic SQLite IMMEDIATE transaction: consume old token and
    optionally mint its rotation successor."""
    token_hash = _hash_token(raw_token)
    now = time.time()
    try:
        with state_db.write_tx() as conn:
            _sweep_consumed_tx(conn, now)

            replayed = conn.execute(
                "SELECT sub FROM consumed_refresh_tokens WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if replayed is not None:
                sub = replayed["sub"] or "?"
                _audit_log.warning("refresh token replay rejected for user %s", sub)
                emit_event("refresh_token_replay", level="WARNING", user=sub)
                return None, None, None

            entry = conn.execute(
                "SELECT sub, created_at, expires_at, absolute_expires_at "
                "FROM refresh_tokens WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if entry is None:
                return None, None, None

            conn.execute("DELETE FROM refresh_tokens WHERE token_hash = ?", (token_hash,))

            absolute_max = _absolute_max()
            absolute_exp = entry["absolute_expires_at"] or (entry["created_at"] + absolute_max)
            idle_ok = now <= entry["expires_at"]
            absolute_ok = now <= absolute_exp
            if not (idle_ok and absolute_ok):
                return None, None, None

            username = entry["sub"]
            conn.execute(
                "INSERT OR REPLACE INTO consumed_refresh_tokens "
                "(token_hash, sub, consumed_at) VALUES (?, ?, ?)",
                (token_hash, username, now),
            )

            new_raw: str | None = None
            if mint_new:
                new_raw = secrets.token_urlsafe(48)
                conn.execute(
                    "INSERT INTO refresh_tokens "
                    "(token_hash, sub, created_at, expires_at, absolute_expires_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        _hash_token(new_raw),
                        username,
                        now,
                        now + _idle_timeout(),
                        absolute_exp,
                    ),
                )
            return username, new_raw, absolute_exp
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("token_store")
        emit_event("token_store_error", level="ERROR", op="consume_issue", error=str(exc))
        raise


def rotate_refresh_token(raw_token: str) -> tuple[str | None, str | None, float | None]:
    """Atomically consume `raw_token` and issue its successor."""
    return _consume_issue(raw_token, mint_new=True)


def consume_refresh_token(raw_token: str) -> tuple[str | None, float | None]:
    """Validate and consume a refresh token without minting a successor."""
    username, _new_raw, carried_absolute = _consume_issue(raw_token, mint_new=False)
    return username, carried_absolute


def validate_refresh_token(token: str) -> tuple[str | None, float | None]:
    """Alias for consume_refresh_token (single-use rotation)."""
    return consume_refresh_token(token)


def revoke_refresh_token(raw_token: str) -> bool:
    token_hash = _hash_token(raw_token)
    try:
        with state_db.write_tx() as conn:
            cur = conn.execute(
                "DELETE FROM refresh_tokens WHERE token_hash = ?",
                (token_hash,),
            )
            return cur.rowcount > 0
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("token_store")
        emit_event("token_store_error", level="ERROR", op="revoke", error=str(exc))
        raise


def revoke_all_for_user(username: str) -> None:
    try:
        with state_db.write_tx() as conn:
            conn.execute("DELETE FROM refresh_tokens WHERE sub = ?", (username,))
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("token_store")
        emit_event("token_store_error", level="ERROR", op="revoke_all", user=username, error=str(exc))
        raise


def cleanup_expired() -> None:
    now = time.time()
    try:
        with state_db.write_tx() as conn:
            conn.execute("DELETE FROM refresh_tokens WHERE expires_at <= ?", (now,))
            _sweep_consumed_tx(conn, now)
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("token_store")
        emit_event("token_store_error", level="ERROR", op="cleanup_expired", error=str(exc))
        raise
