"""Gate 2b (PLAN.md S2, S20): WebSocket terminal hijack + root-env leak.

Harness: ``conftest.py`` sets ``SYSTEMHELM_ADMIN_USERS=root,testuser``.
``requires_admin`` re-reads that env var on every request, but the ticket
endpoint only needs ``get_current_user`` (any authenticated user). This
module narrows the admin list to ``root``-only anyway (Gate 2a pattern) so
``testuser`` unambiguously exercises the non-admin path.

WS-test approach: ``fastapi.testclient.TestClient.websocket_connect``
(Starlette 1.0.0 in the venv — full WS support, no unit-level fallback
needed). Rejections surface as ``WebSocketDisconnect``; the chosen close
code is **4403** for every handshake-guard rejection (missing/cross-origin
``Origin``/``Referer``, missing/invalid/reused/expired ticket). 4403 was
picked over 4001 so a guard rejection is distinguishable from the
pre-existing 4001 auth failures (missing/invalid JWT); the range 4000-4999
is application-defined per RFC 6455.

TDD: every test below FAILS before the fix (no ticket endpoint → 404, no
origin guard → handshake wrongly accepted, no ``build_terminal_env``
helper → AttributeError) and PASSES after it.
"""

import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.core.auth import create_access_token
from backend.app.main import app
from backend.app.api import terminal as terminal_module

ADMIN_USER = "root"
NON_ADMIN_USER = "testuser"

# TestClient's default Host; Origin must match it to pass the guard.
WS_HOST = "testserver"
WS_URL = "ws://testserver/ws/terminal"
MATCHING_ORIGIN = f"http://{WS_HOST}"


@pytest.fixture(autouse=True)
def _admins_root_only(monkeypatch):
    """Narrow the admin list to root; testuser acts as non-admin."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root")


@pytest.fixture(autouse=True)
def _clean_tickets():
    """Isolate the one-time ticket store between tests."""
    tickets = getattr(terminal_module, "_TICKETS", None)
    if tickets is not None:
        tickets.clear()
    yield
    tickets = getattr(terminal_module, "_TICKETS", None)
    if tickets is not None:
        tickets.clear()


def _authed_client(username: str) -> TestClient:
    token, _ = create_access_token(username, expires_delta=timedelta(hours=1))
    client = TestClient(app)
    # terminal_ws reads the api_token cookie directly.
    client.cookies.set("api_token", token)
    return client


def _issue_ticket(client: TestClient) -> str:
    response = client.get("/api/terminal/ticket")
    assert response.status_code == 200, response.text
    body = response.json()
    assert "ticket" in body
    return body["ticket"]


def _fake_pty(monkeypatch):
    """Neutralize pty/pwd so an accepted handshake spawns nothing real."""
    monkeypatch.setattr(
        terminal_module.pwd,
        "getpwnam",
        lambda username: SimpleNamespace(pw_uid=65534, pw_gid=65534, pw_dir="/tmp"),
    )
    monkeypatch.setattr(terminal_module.pty, "fork", lambda: (999999, 199))

    async def _noop_reader(fd, websocket, on_close):
        return None

    async def _noop_writer(fd, websocket, on_close, activity_callback=None):
        return None

    monkeypatch.setattr(terminal_module, "_pty_reader", _noop_reader)
    monkeypatch.setattr(terminal_module, "_pty_writer", _noop_writer)


def test_handshake_without_origin_rejected():
    """No Origin/Referer at all → guard rejects with 4403 (pre-fix: accepted)."""
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/ws/terminal?ticket={ticket}"):
            pass
    assert exc_info.value.code == 4403


def test_handshake_cross_origin_rejected():
    """Origin https://evil.example → guard rejects with 4403 (pre-fix: accepted)."""
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/terminal?ticket={ticket}",
            headers={"origin": "https://evil.example"},
        ):
            pass
    assert exc_info.value.code == 4403


def test_valid_ticket_matching_origin_accepted(monkeypatch):
    """Valid ticket + matching Origin → handshake accepted (pre-fix: 404 on ticket)."""
    _fake_pty(monkeypatch)
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    with client.websocket_connect(
        f"/ws/terminal?ticket={ticket}",
        headers={"origin": MATCHING_ORIGIN},
    ):
        pass


def test_reused_ticket_rejected(monkeypatch):
    """Single-use ticket: first connect consumes it, second → 4403."""
    _fake_pty(monkeypatch)
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    with client.websocket_connect(
        f"/ws/terminal?ticket={ticket}",
        headers={"origin": MATCHING_ORIGIN},
    ):
        pass
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/terminal?ticket={ticket}",
            headers={"origin": MATCHING_ORIGIN},
        ):
            pass
    assert exc_info.value.code == 4403


def test_expired_ticket_rejected():
    """Ticket past its 60 s TTL → 4403."""
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    username, _ = terminal_module._TICKETS[ticket]
    terminal_module._TICKETS[ticket] = (username, time.time() - 1)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/terminal?ticket={ticket}",
            headers={"origin": MATCHING_ORIGIN},
        ):
            pass
    assert exc_info.value.code == 4403


def test_ticket_bound_to_other_user_rejected(monkeypatch):
    """Ticket issued to root cannot be used by testuser's cookie → 4403."""
    _fake_pty(monkeypatch)
    root_client = _authed_client(ADMIN_USER)
    ticket = _issue_ticket(root_client)
    other_client = _authed_client(NON_ADMIN_USER)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with other_client.websocket_connect(
            f"/ws/terminal?ticket={ticket}",
            headers={"origin": MATCHING_ORIGIN},
        ):
            pass
    assert exc_info.value.code == 4403


def test_missing_ticket_rejected():
    """No ?ticket= param at all → 4403 (pre-fix: accepted)."""
    client = _authed_client(NON_ADMIN_USER)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/terminal", headers={"origin": MATCHING_ORIGIN}):
            pass
    assert exc_info.value.code == 4403


def test_child_env_is_exact_allowlist(monkeypatch):
    """Child-branch env is exactly the 7-key allowlist (pre-fix: helper missing)."""
    monkeypatch.setenv("SYSTEMHELM_JWT_SECRET", "leaked-if-inherited")
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root")
    clean_env = terminal_module.build_terminal_env(NON_ADMIN_USER, "/home/testuser")
    assert set(clean_env.keys()) == {
        "USER",
        "LOGNAME",
        "HOME",
        "SHELL",
        "TERM",
        "COLORTERM",
        "PATH",
    }
    assert clean_env == {
        "USER": NON_ADMIN_USER,
        "LOGNAME": NON_ADMIN_USER,
        "HOME": "/home/testuser",
        "SHELL": "/bin/bash",
        "TERM": "xterm-256color",
        "COLORTERM": "truecolor",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
    }
    assert not [key for key in clean_env if key.startswith("SYSTEMHELM_")]


def test_ticket_endpoint_requires_auth():
    """Unauthenticated GET /api/terminal/ticket → 401 (pre-fix: 404)."""
    response = TestClient(app).get("/api/terminal/ticket")
    assert response.status_code == 401


def test_ticket_roundtrip_single_use_at_store_level():
    """Store-level: consume deletes the ticket so it cannot be replayed."""
    token = terminal_module.issue_terminal_ticket(NON_ADMIN_USER)
    assert terminal_module.consume_terminal_ticket(token) == NON_ADMIN_USER
    assert terminal_module.consume_terminal_ticket(token) is None


def test_expired_ticket_rejected_and_swept():
    """M1: an expired ticket is rejected AND expired entries are purged.

    The rejected ticket itself is popped by consume_ no matter what, so a
    sweep assertion on it alone always passes — the bystander expired entry
    is the real discriminator: it survives iff the lazy purge is missing.
    """
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    terminal_module._TICKETS[ticket] = (NON_ADMIN_USER, time.time() - 1)
    bystander = terminal_module.issue_terminal_ticket(NON_ADMIN_USER)
    terminal_module._TICKETS[bystander] = (NON_ADMIN_USER, time.time() - 1)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/terminal?ticket={ticket}",
            headers={"origin": MATCHING_ORIGIN},
        ):
            pass
    assert exc_info.value.code == 4403
    assert ticket not in terminal_module._TICKETS
    assert bystander not in terminal_module._TICKETS


def test_issue_purges_expired_tickets():
    """M1: lazy sweep on issue_ drops expired entries (no background thread)."""
    stale = terminal_module.issue_terminal_ticket(NON_ADMIN_USER)
    terminal_module._TICKETS[stale] = (NON_ADMIN_USER, time.time() - 1)
    fresh = terminal_module.issue_terminal_ticket(NON_ADMIN_USER)
    assert stale not in terminal_module._TICKETS
    assert fresh in terminal_module._TICKETS


def test_consume_purges_expired_tickets():
    """M1: lazy sweep on consume_ drops other expired entries."""
    stale = terminal_module.issue_terminal_ticket(NON_ADMIN_USER)
    terminal_module._TICKETS[stale] = (NON_ADMIN_USER, time.time() - 1)
    fresh = terminal_module.issue_terminal_ticket(NON_ADMIN_USER)
    # Re-expire stale (the issue_ above already swept it) then sweep via consume_.
    terminal_module._TICKETS[stale] = (NON_ADMIN_USER, time.time() - 1)
    assert terminal_module.consume_terminal_ticket(fresh) == NON_ADMIN_USER
    assert stale not in terminal_module._TICKETS


def test_port_aware_allowed_origin(monkeypatch):
    """L1: allowed_origin=https://host:8443 accepts :8443, rejects :9443."""
    _fake_pty(monkeypatch)
    monkeypatch.setattr(terminal_module.settings, "allowed_origin", "https://host:8443")
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    with client.websocket_connect(
        f"/ws/terminal?ticket={ticket}",
        headers={"origin": "https://host:8443"},
    ):
        pass
    ticket2 = _issue_ticket(client)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/terminal?ticket={ticket2}",
            headers={"origin": "https://host:9443"},
        ):
            pass
    assert exc_info.value.code == 4403


def test_allowed_origin_default_port_normalization(monkeypatch):
    """L1: default-port elision aligns with dependencies semantics —
    allowed https://host accepts https://host:443.

    The accept case alone also passes with a broken strip-ALL-ports
    normalization, so the non-default-port rejection below is the real
    discriminator: it fails iff elision is not limited to 80/443.
    """
    _fake_pty(monkeypatch)
    monkeypatch.setattr(terminal_module.settings, "allowed_origin", "https://host")
    client = _authed_client(NON_ADMIN_USER)
    ticket = _issue_ticket(client)
    with client.websocket_connect(
        f"/ws/terminal?ticket={ticket}",
        headers={"origin": "https://host:443"},
    ):
        pass
    ticket2 = _issue_ticket(client)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/terminal?ticket={ticket2}",
            headers={"origin": "https://host:8443"},
        ):
            pass
    assert exc_info.value.code == 4403
