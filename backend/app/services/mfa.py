"""TOTP second factor: enrollment store, secret encryption and code verification.

Backed by the shared WAL-mode SQLite database (`state_db`) so multi-worker
Gunicorn deployments share atomic, crash-safe state with lock-free reads
(`status`, `is_enrolled`) and `BEGIN IMMEDIATE` writes (`begin_setup`,
`activate`, `disable`, `verify_code`).

TOTP secrets are encrypted at rest with Fernet under a key derived from
SYSTEMHELM_JWT_SECRET. Rotating the JWT secret invalidates enrollments.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import io
import json
import logging
import secrets
import sqlite3
import sys
import time

import pyotp
import segno
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend.app.schemas import settings
from backend.app.services import state_db
from backend.app.services.observability import emit_event, metrics

_audit_log = logging.getLogger("systemhelm.audit")

ISSUER_NAME = "SystemHelm"
STEP_SECONDS = 30
VALID_WINDOW = 1
RECOVERY_CODE_COUNT = 10
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PENDING_SWEEP_SECONDS = 900


def _fernet() -> Fernet:
    key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"systemhelm-mfa-secret-v1",
    ).derive(settings.jwt_secret_key.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def _decrypt(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError, TypeError):
        return None


def _hash_recovery(code: str) -> str:
    normalized = code.strip().upper().replace("-", "").replace(" ", "")
    return hashlib.sha256(normalized.encode()).hexdigest()


def _new_recovery_codes() -> list[str]:
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(8))
        codes.append(f"{raw[:4]}-{raw[4:]}")
    return codes


def _qr_data_uri(uri: str) -> str:
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(buffer, kind="svg", scale=4)
    encoded = base64.b64encode(buffer.getvalue()).decode()
    return f"data:image/svg+xml;base64,{encoded}"


def _match_counter(secret: str, code: str) -> int | None:
    totp = pyotp.TOTP(secret)
    current = int(time.time()) // STEP_SECONDS
    for counter in range(current - VALID_WINDOW, current + VALID_WINDOW + 1):
        if hmac.compare_digest(totp.at(counter * STEP_SECONDS), code):
            return counter
    return None


def _parse_recovery(raw_json: str | None) -> dict:
    if not raw_json:
        return {}
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def status(username: str) -> dict:
    """Read-only lookup — acquires no write lock."""
    cutoff = time.time() - PENDING_SWEEP_SECONDS
    try:
        with state_db.read_conn() as conn:
            row = conn.execute(
                "SELECT enabled, pending_secret, pending_at, created_at, recovery_json "
                "FROM mfa_users WHERE username = ?",
                (username,),
            ).fetchone()
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("mfa")
        emit_event("mfa_store_error", level="ERROR", op="status", user=username, error=str(exc))
        raise
    if row is None:
        return {
            "enabled": False,
            "pending": False,
            "recovery_codes_left": 0,
            "created_at": None,
        }
    pending_valid = bool(row["pending_secret"]) and (row["pending_at"] or 0) >= cutoff
    recovery = _parse_recovery(row["recovery_json"])
    return {
        "enabled": bool(row["enabled"]),
        "pending": pending_valid,
        "recovery_codes_left": len(recovery),
        "created_at": row["created_at"],
    }


def is_enrolled(username: str) -> bool:
    """Fast read-only check — acquires no write lock."""
    try:
        with state_db.read_conn() as conn:
            row = conn.execute(
                "SELECT enabled FROM mfa_users WHERE username = ?",
                (username,),
            ).fetchone()
            return bool(row and row["enabled"])
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("mfa")
        emit_event("mfa_store_error", level="ERROR", op="is_enrolled", user=username, error=str(exc))
        raise


def begin_setup(username: str) -> dict:
    """Generate a candidate secret and stage it as pending."""
    secret = pyotp.random_base32()
    uri = pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=ISSUER_NAME)
    now = time.time()
    cutoff = now - PENDING_SWEEP_SECONDS
    encrypted = _encrypt(secret)
    try:
        with state_db.write_tx() as conn:
            conn.execute(
                "UPDATE mfa_users SET pending_secret = NULL, pending_at = NULL "
                "WHERE pending_at IS NOT NULL AND pending_at < ?",
                (cutoff,),
            )
            conn.execute(
                "INSERT INTO mfa_users (username, pending_secret, pending_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(username) DO UPDATE SET "
                "pending_secret = excluded.pending_secret, "
                "pending_at = excluded.pending_at",
                (username, encrypted, now),
            )
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("mfa")
        emit_event("mfa_store_error", level="ERROR", op="begin_setup", user=username, error=str(exc))
        raise
    return {"secret": secret, "provisioning_uri": uri, "qr_svg": _qr_data_uri(uri)}


def activate(username: str, code: str) -> tuple[bool, list[str]]:
    """Confirm the pending secret with a live code, then make it active."""
    now = time.time()
    cutoff = now - PENDING_SWEEP_SECONDS
    try:
        with state_db.write_tx() as conn:
            conn.execute(
                "UPDATE mfa_users SET pending_secret = NULL, pending_at = NULL "
                "WHERE pending_at IS NOT NULL AND pending_at < ?",
                (cutoff,),
            )
            row = conn.execute(
                "SELECT pending_secret FROM mfa_users WHERE username = ?",
                (username,),
            ).fetchone()
            if row is None or not row["pending_secret"]:
                return False, []
            encrypted = row["pending_secret"]
            secret = _decrypt(encrypted)
            if not secret or _match_counter(secret, code.strip()) is None:
                return False, []
            codes = _new_recovery_codes()
            recovery = {_hash_recovery(c): 0 for c in codes}
            conn.execute(
                "UPDATE mfa_users SET "
                "enabled = 1, secret = ?, pending_secret = NULL, pending_at = NULL, "
                "created_at = ?, last_counter = -1, recovery_json = ? "
                "WHERE username = ?",
                (encrypted, now, json.dumps(recovery), username),
            )
            return True, codes
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("mfa")
        emit_event("mfa_store_error", level="ERROR", op="activate", user=username, error=str(exc))
        raise


def disable(username: str) -> None:
    try:
        with state_db.write_tx() as conn:
            conn.execute("DELETE FROM mfa_users WHERE username = ?", (username,))
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("mfa")
        emit_event("mfa_store_error", level="ERROR", op="disable", user=username, error=str(exc))
        raise


def verify_code(username: str, code: str) -> tuple[bool, str]:
    """Validate a second factor. Returns (ok, reason)."""
    raw = code.strip()
    if not raw:
        return False, "invalid"
    try:
        with state_db.write_tx() as conn:
            row = conn.execute(
                "SELECT enabled, secret, last_counter, recovery_json "
                "FROM mfa_users WHERE username = ?",
                (username,),
            ).fetchone()
            if row is None or not row["enabled"]:
                return False, "disabled"
            recovery = _parse_recovery(row["recovery_json"])
            digest = _hash_recovery(raw)
            if digest in recovery:
                del recovery[digest]
                conn.execute(
                    "UPDATE mfa_users SET recovery_json = ? WHERE username = ?",
                    (json.dumps(recovery), username),
                )
                return True, "recovery"
            secret = _decrypt(row["secret"] or "")
            if not secret:
                return False, "invalid"
            counter = _match_counter(secret, raw)
            if counter is None:
                return False, "invalid"
            if counter <= int(row["last_counter"]):
                _audit_log.warning("replayed TOTP code rejected for user %s", username)
                emit_event("mfa_totp_replay", level="WARNING", user=username)
                return False, "replayed"
            conn.execute(
                "UPDATE mfa_users SET last_counter = ? WHERE username = ?",
                (counter, username),
            )
            return True, "totp"
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("mfa")
        emit_event("mfa_store_error", level="ERROR", op="verify_code", user=username, error=str(exc))
        raise


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.app.services.mfa",
        description="Manage SystemHelm two-factor enrollments (run as root).",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", metavar="USERNAME", help="print a user's enrollment state")
    group.add_argument(
        "--disable",
        metavar="USERNAME",
        help="remove a user's enrollment — the lockout escape hatch",
    )
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps(status(args.status), indent=2))
        return 0
    disable(args.disable)
    print(f"Two-factor enrollment removed for {args.disable}.")
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
