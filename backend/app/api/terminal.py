import asyncio
from collections.abc import Iterator, MutableMapping
import grp
import json
import logging
import os
import pty
import pwd
import secrets
import select
import sqlite3
import struct
import subprocess
import sys
import termios
import time
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, Cookie
from backend.app.core.auth import verify_token
from backend.app.dependencies import get_current_user
from backend.app.schemas import settings
from backend.app.services import state_db
from backend.app.services.observability import emit_event, metrics

logger = logging.getLogger("systemhelm.terminal")

router = APIRouter(tags=["terminal"])

MAX_SESSIONS_PER_USER = 3
ACTIVE_SESSIONS: dict[str, dict] = {}
SESSION_ID = 0
SESSION_ID_LOCK = asyncio.Lock()
IDLE_TIMEOUT = 600
HEARTBEAT_INTERVAL = 30

# One-time WebSocket tickets stored in shared WAL-mode SQLite so multi-worker
# Gunicorn deployments share ticket state across all workers.
TICKET_TTL = 60

_PTY_HELPER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "services",
    "_pty_helper.py",
)


class _SqliteTicketStore(MutableMapping):
    """MutableMapping view over `state_db.terminal_tickets` for shared
    cross-worker ticket storage and backwards-compatible test inspection."""

    def __getitem__(self, ticket: str) -> tuple[str, float]:
        with state_db.read_conn() as conn:
            row = conn.execute(
                "SELECT username, expires_at FROM terminal_tickets WHERE ticket = ?",
                (ticket,),
            ).fetchone()
            if row is None:
                raise KeyError(ticket)
            return (row["username"], float(row["expires_at"]))

    def __setitem__(self, ticket: str, value: tuple[str, float]) -> None:
        username, expires_at = value
        with state_db.write_tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO terminal_tickets (ticket, username, expires_at) "
                "VALUES (?, ?, ?)",
                (ticket, username, float(expires_at)),
            )

    def __delitem__(self, ticket: str) -> None:
        with state_db.write_tx() as conn:
            cur = conn.execute("DELETE FROM terminal_tickets WHERE ticket = ?", (ticket,))
            if cur.rowcount == 0:
                raise KeyError(ticket)

    def __iter__(self) -> Iterator[str]:
        with state_db.read_conn() as conn:
            rows = conn.execute("SELECT ticket FROM terminal_tickets").fetchall()
            return iter([r["ticket"] for r in rows])

    def __len__(self) -> int:
        with state_db.read_conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM terminal_tickets").fetchone()
            return int(row["c"]) if row else 0

    def clear(self) -> None:
        with state_db.write_tx() as conn:
            conn.execute("DELETE FROM terminal_tickets")


_TICKETS = _SqliteTicketStore()


def issue_terminal_ticket(username: str) -> str:
    """Mint a single-use ticket bound to *username*, valid for TICKET_TTL."""
    ticket = secrets.token_urlsafe(32)
    now = time.time()
    try:
        with state_db.write_tx() as conn:
            conn.execute("DELETE FROM terminal_tickets WHERE expires_at < ?", (now,))
            conn.execute(
                "INSERT INTO terminal_tickets (ticket, username, expires_at) VALUES (?, ?, ?)",
                (ticket, username, now + TICKET_TTL),
            )
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("terminal_tickets")
        emit_event("terminal_ticket_error", level="ERROR", op="issue", user=username, error=str(exc))
        raise
    return ticket


def consume_terminal_ticket(ticket: str) -> str | None:
    """Atomically consume *ticket* across workers; return username or None."""
    now = time.time()
    try:
        with state_db.write_tx() as conn:
            row = conn.execute(
                "SELECT username, expires_at FROM terminal_tickets WHERE ticket = ?",
                (ticket,),
            ).fetchone()
            conn.execute("DELETE FROM terminal_tickets WHERE ticket = ?", (ticket,))
            conn.execute("DELETE FROM terminal_tickets WHERE expires_at < ?", (now,))
            if row is None:
                return None
            if now > float(row["expires_at"]):
                return None
            return str(row["username"])
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("terminal_tickets")
        emit_event("terminal_ticket_error", level="ERROR", op="consume", error=str(exc))
        raise


def _normalize_origin(value: str) -> str | None:
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if not host:
            return None
        scheme = (parsed.scheme or "").lower()
        if not scheme:
            return None
        origin_str = f"{scheme}://{host}"
        try:
            port = parsed.port
        except ValueError:
            return None
        if port and port not in (80, 443):
            origin_str += f":{port}"
        return origin_str
    except Exception:
        return None


def is_allowed_terminal_origin(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin") or websocket.headers.get("referer")
    if not origin:
        return False
    try:
        origin_host = (urlparse(origin).hostname or "").lower()
    except Exception:
        return False
    if not origin_host:
        return False
    request_host = websocket.headers.get("host", "").split(":")[0].lower()
    if origin_host == request_host:
        return True
    allowed = (settings.allowed_origin or "").strip()
    if allowed:
        origin_norm = _normalize_origin(origin)
        allowed_norm = _normalize_origin(allowed)
        if origin_norm is not None and origin_norm == allowed_norm:
            return True
    return False


def build_terminal_env(username: str, home: str) -> dict[str, str]:
    """Exact allowlist for the pty child environment."""
    return {
        "USER": username,
        "LOGNAME": username,
        "HOME": home,
        "SHELL": "/bin/bash",
        "TERM": "xterm-256color",
        "COLORTERM": "truecolor",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
    }


def _spawn_terminal_pty(username: str, uid: int, gid: int, home: str) -> tuple[int, int]:
    """Spawn an interactive shell attached to a new PTY without calling
    ``pty.fork()`` in a multi-threaded process.

    Uses ``pty.openpty()`` + ``subprocess.Popen`` (C-level ``_posixsubprocess``
    handles ``setsid``, ``setgroups``, ``setgid``, ``setuid``, ``chdir``, and
    ``execve`` without touching Python locks in the child).
    """
    master_fd, slave_fd = pty.openpty()
    clean_env = build_terminal_env(username, home)
    all_gids = [gid]
    try:
        all_gids = [g.gr_gid for g in grp.getgrall() if username in g.gr_mem]
        if gid not in all_gids:
            all_gids.append(gid)
    except Exception:
        all_gids = [gid]

    popen_kwargs: dict = {
        "stdin": slave_fd,
        "stdout": slave_fd,
        "stderr": slave_fd,
        "start_new_session": True,
        "cwd": home,
        "env": clean_env,
        "close_fds": True,
    }
    if os.geteuid() == 0:
        popen_kwargs["user"] = uid
        popen_kwargs["group"] = gid
        popen_kwargs["extra_groups"] = all_gids

    try:
        proc = subprocess.Popen([sys.executable, _PTY_HELPER_PATH], **popen_kwargs)
    except Exception:
        os.close(master_fd)
        raise
    finally:
        os.close(slave_fd)

    return proc.pid, master_fd


@router.get("/api/terminal/ticket")
def terminal_ticket(username: str = Depends(get_current_user)):
    """Issue a one-time ticket for the /ws/terminal handshake."""
    return {"ticket": issue_terminal_ticket(username)}


def _next_session_id() -> int:
    global SESSION_ID
    SESSION_ID += 1
    return SESSION_ID


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    try:
        fcntl = __import__("fcntl")
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except (OSError, ImportError):
        pass


async def _pty_reader(fd: int, websocket: WebSocket, on_close: callable) -> None:
    loop = asyncio.get_event_loop()
    try:
        while True:
            r, _, _ = await loop.run_in_executor(None, select.select, [fd], [], [], 0.05)
            if not r:
                continue
            try:
                data = os.read(fd, 65536)
                if not data:
                    break
                await websocket.send_bytes(data)
            except OSError:
                break
            except WebSocketDisconnect:
                break
    except Exception:
        pass
    finally:
        on_close()


async def _pty_writer(fd: int, websocket: WebSocket, on_close: callable, activity_callback: callable = None) -> None:
    loop = asyncio.get_event_loop()
    try:
        while True:
            message = await websocket.receive()
            if message is None:
                break
            if "type" in message and message["type"] == "websocket.disconnect":
                break
            if activity_callback:
                activity_callback()
            if "bytes" in message:
                data = message["bytes"]
                if data:
                    await loop.run_in_executor(None, os.write, fd, data)
            elif "text" in message:
                text = message["text"]
                try:
                    payload = json.loads(text)
                    if payload.get("type") == "resize":
                        _set_winsize(fd, payload["rows"], payload["cols"])
                        continue
                    if payload.get("type") == "pong":
                        continue
                except (json.JSONDecodeError, KeyError, TypeError):
                    pass
                if text:
                    await loop.run_in_executor(None, os.write, fd, text.encode())
    except Exception:
        pass
    finally:
        on_close()


def _takeover_existing_session(username: str) -> None:
    """Terminate any existing shell for *username* across ALL workers."""
    # 1. Check shared SQLite table first (handles shells running on other workers).
    remote_pid: int | None = None
    try:
        with state_db.write_tx() as conn:
            row = conn.execute(
                "SELECT pid, worker_pid FROM terminal_sessions WHERE username = ?",
                (username,),
            ).fetchone()
            if row is not None:
                remote_pid = int(row["pid"])
                conn.execute("DELETE FROM terminal_sessions WHERE username = ?", (username,))
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("terminal_sessions")
        emit_event("terminal_session_error", level="ERROR", op="takeover", user=username, error=str(exc))

    local_existing = ACTIVE_SESSIONS.pop(username, None)
    if local_existing and local_existing.get("active"):
        local_pid = local_existing["pid"]
        try:
            os.kill(local_pid, 9)
            os.waitpid(local_pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass
        try:
            os.close(local_existing["fd"])
        except OSError:
            pass
        if remote_pid == local_pid:
            remote_pid = None
        logger.info("Terminal: Session takeover (local) for user %s", username)
        emit_event("terminal_session_takeover", user=username, scope="local", killed_pid=local_pid)

    if remote_pid is not None:
        try:
            os.kill(remote_pid, 9)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        logger.info("Terminal: Session takeover (cross-worker) for user %s (pid %s)", username, remote_pid)
        emit_event("terminal_session_takeover", user=username, scope="cross_worker", killed_pid=remote_pid)


def _register_terminal_session(username: str, pid: int) -> None:
    try:
        with state_db.write_tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO terminal_sessions (username, pid, worker_pid, created_at) "
                "VALUES (?, ?, ?, ?)",
                (username, pid, os.getpid(), time.time()),
            )
    except (OSError, sqlite3.Error) as exc:
        metrics.record_state_error("terminal_sessions")
        emit_event("terminal_session_error", level="ERROR", op="register", user=username, error=str(exc))


def _unregister_terminal_session(username: str, pid: int) -> None:
    try:
        with state_db.write_tx() as conn:
            conn.execute(
                "DELETE FROM terminal_sessions WHERE username = ? AND pid = ?",
                (username, pid),
            )
    except (OSError, sqlite3.Error):
        pass


def active_terminal_sessions_count() -> int:
    """Count live terminal sessions across all workers (pruning dead PIDs)."""
    try:
        with state_db.write_tx() as conn:
            rows = conn.execute("SELECT username, pid FROM terminal_sessions").fetchall()
            alive = 0
            for r in rows:
                try:
                    os.kill(int(r["pid"]), 0)
                    alive += 1
                except ProcessLookupError:
                    conn.execute(
                        "DELETE FROM terminal_sessions WHERE username = ? AND pid = ?",
                        (r["username"], r["pid"]),
                    )
                except PermissionError:
                    alive += 1
                except OSError:
                    pass
            return alive
    except (OSError, sqlite3.Error):
        return len(ACTIVE_SESSIONS)


@router.websocket("/ws/terminal")
async def terminal_ws(
    websocket: WebSocket,
    api_token: str = Cookie(None),
    ticket: str | None = Query(None),
):
    global ACTIVE_SESSIONS

    if not api_token:
        await websocket.close(code=4001, reason="Not authenticated")
        return

    payload = verify_token(api_token)
    if payload is None:
        await websocket.close(code=4001, reason="Invalid token")
        return

    username: str = payload.get("sub", "unknown")

    # Handshake guards run BEFORE accept(): same-origin + one-time ticket.
    if not is_allowed_terminal_origin(websocket):
        await websocket.close(code=4403, reason="Cross-origin request blocked")
        return

    consumed_user = await asyncio.to_thread(consume_terminal_ticket, ticket) if ticket else None
    if consumed_user != username:
        await websocket.close(code=4403, reason="Invalid or expired ticket")
        return

    await asyncio.to_thread(_takeover_existing_session, username)

    await websocket.accept()
    logger.info("Terminal: session opened for user %s (ticket %s...)", username, ticket[:8])

    try:
        pw = await asyncio.to_thread(pwd.getpwnam, username)
        uid = pw.pw_uid
        gid = pw.pw_gid
        home = pw.pw_dir
    except KeyError:
        await websocket.send_text(f"\r\n\x1b[31mUser '{username}' not found on this system.\x1b[0m\r\n")
        await websocket.close(code=4003, reason="User not found")
        return

    pid, fd = await asyncio.to_thread(_spawn_terminal_pty, username, uid, gid, home)
    await asyncio.to_thread(_register_terminal_session, username, pid)

    session_id = _next_session_id()
    session_closed = False
    last_activity = asyncio.get_event_loop().time()

    def update_activity():
        nonlocal last_activity
        last_activity = asyncio.get_event_loop().time()

    def on_session_close() -> None:
        nonlocal session_closed
        if session_closed:
            return
        session_closed = True
        if ACTIVE_SESSIONS.get(username, {}).get("pid") == pid:
            ACTIVE_SESSIONS.pop(username, None)
        _unregister_terminal_session(username, pid)
        logger.info("Terminal: session closed for user %s", username)
        try:
            os.kill(pid, 9)
            os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass
        try:
            os.close(fd)
        except OSError:
            pass

    ACTIVE_SESSIONS[username] = {
        "session_id": session_id,
        "pid": pid,
        "fd": fd,
        "active": True,
        "created": asyncio.get_event_loop().time(),
    }

    try:
        reader = asyncio.create_task(_pty_reader(fd, websocket, on_session_close))
        writer = asyncio.create_task(_pty_writer(fd, websocket, on_session_close, update_activity))

        async def heartbeat():
            while not session_closed:
                await asyncio.sleep(HEARTBEAT_INTERVAL)
                if session_closed:
                    break
                try:
                    await websocket.send_json({"type": "ping"})
                except Exception:
                    pass

        async def idle_check():
            nonlocal last_activity
            while not session_closed:
                await asyncio.sleep(5)
                current = asyncio.get_event_loop().time()
                if current - last_activity > IDLE_TIMEOUT:
                    try:
                        await websocket.send_text("\n\r\x1b[33mSession closed (idle timeout)\x1b[0m\n\r")
                    except Exception:
                        pass
                    on_session_close()
                    break

        idle_task = asyncio.create_task(idle_check())
        heartbeat_task = asyncio.create_task(heartbeat())

        done, pending = await asyncio.wait(
            {reader, writer},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        idle_task.cancel()
        heartbeat_task.cancel()
    except Exception as e:
        logger.error("Terminal error for %s: %s", username, e)
    finally:
        on_session_close()
