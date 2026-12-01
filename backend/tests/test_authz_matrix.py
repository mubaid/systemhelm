"""Gate 2a (PLAN.md S1): non-admin users must get 403 on mutating routes.

Harness: ``conftest.py`` sets ``SYSTEMHELM_ADMIN_USERS=root,testuser``.
``requires_admin`` re-reads that env var on every request
(``settings.refresh_admin_users()``), so this module narrows it to ``root``
only — ``root`` is the admin user, ``testuser`` the non-admin user. Both
names come from conftest; no new users are invented.

TDD: every ``test_non_admin_*`` case FAILS (non-403) before the fix and
PASSES (403) after it. Admin cases assert ``status != 403`` (never exact
success — system dependencies such as docker may be absent in CI).
"""

from datetime import timedelta
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.core.auth import create_access_token
from backend.app.main import app

ADMIN_USER = "root"
NON_ADMIN_USER = "testuser"


@pytest.fixture(autouse=True)
def _admins_root_only(monkeypatch):
    """Narrow the admin list to root; testuser acts as non-admin."""
    monkeypatch.setenv("SYSTEMHELM_ADMIN_USERS", "root")


def _headers(username: str) -> dict:
    token, _ = create_access_token(username, expires_delta=timedelta(hours=1))
    # POST + Bearer requires an Origin/Referer header (dependencies.py).
    return {"Authorization": f"Bearer {token}", "Origin": "http://test"}


# (method, path, json body, is_streaming). Streaming bodies are never
# consumed — status is asserted on open and the stream is closed unread
# (docker logs uses `-f` follow mode; apt streams would start an upgrade).
MUTATING_ROUTES = [
    ("POST", "/api/docker/containers/nonexistent-test-container/control", {"action": "start"}, False),
    ("GET", "/api/docker/containers/stats", None, False),
    ("GET", "/api/docker/containers/nonexistent-test-container/inspect", None, False),
    ("GET", "/api/docker/containers/nonexistent-test-container/logs/stream", None, True),
    ("GET", "/api/docker/images", None, False),
    ("GET", "/api/docker/networks", None, False),
    ("GET", "/api/docker/volumes", None, False),
    ("POST", "/api/services/nonexistent-test-service/control", {"action": "restart"}, False),
    ("POST", "/api/apps/uninstall", {"name": "nonexistent-test-pkg"}, False),
    ("POST", "/api/store/install", {"id": "nonexistent-test-app"}, False),
    ("GET", "/api/apt/upgrade/stream", None, True),
    ("GET", "/api/apt/upgrade/selected/stream?packages=nonexistent-test-pkg", None, True),
    ("POST", "/api/timers/nonexistent-test.timer/enable", None, False),
    ("POST", "/api/timers/nonexistent-test.timer/disable", None, False),
    # Gate 3c S22: script reads are admin-gated (mutations already were).
    ("GET", "/api/scripts", None, False),
    ("GET", "/api/scripts/nonexistent-test-script", None, False),
]


async def _request_status(client: AsyncClient, method: str, path: str, body, headers: dict, streaming: bool) -> int:
    if streaming:
        async with client.stream(method, path, headers=headers) as response:
            return response.status_code
    kwargs = {"headers": headers}
    if body is not None:
        kwargs["json"] = body
    response = await client.request(method, path, **kwargs)
    return response.status_code


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path,body,streaming",
    MUTATING_ROUTES,
    ids=[f"{m} {p}" for m, p, _, _ in MUTATING_ROUTES],
)
async def test_non_admin_gets_403_on_mutating_routes(method, path, body, streaming):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        status = await _request_status(client, method, path, body, _headers(NON_ADMIN_USER), streaming)
    assert status == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path,body,streaming",
    MUTATING_ROUTES,
    ids=[f"{m} {p}" for m, p, _, _ in MUTATING_ROUTES],
)
async def test_admin_not_403_on_mutating_routes(method, path, body, streaming):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        status = await _request_status(client, method, path, body, _headers(ADMIN_USER), streaming)
    assert status != 403


@pytest.mark.asyncio
async def test_me_returns_200_for_both_users():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for username in (ADMIN_USER, NON_ADMIN_USER):
            response = await client.get("/api/auth/me", headers=_headers(username))
            assert response.status_code == 200
            assert response.json()["username"] == username


@pytest.mark.asyncio
async def test_login_unaffected():
    with patch("backend.app.api.auth.authenticate_user", return_value=True):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/auth/login", json={"username": "gate2aloginuser", "password": "secret"}
            )
    assert response.status_code == 200
