"""Gate 3b: CSRF on session endpoints + composite login throttle.

CSRF: POST /api/auth/refresh and POST /api/auth/logout require the
X-CSRF-Token header to equal the csrf_token cookie (same comparison as
dependencies.get_current_user). Login stays CSRF-free (no session yet).

Throttle: login is limited per (user, IP) AND per IP-wide bucket, so
rotating usernames from one client still trips a 429 while one user's
failures never consume another user's budget.
"""

from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.services import rate_limiter as rl


@pytest.fixture(autouse=True)
def _isolated_rate_buckets():
    rl._buckets.clear()
    yield
    rl._buckets.clear()


def _csrf_headers(client: AsyncClient) -> dict:
    return {"X-CSRF-Token": client.cookies.get("csrf_token")}


async def _login(client: AsyncClient, username: str, password: str = "secret"):
    with patch("backend.app.api.auth.authenticate_user", return_value=True):
        response = await client.post(
            "/api/auth/login", json={"username": username, "password": password}
        )
    assert response.status_code == 200
    return response


async def _failed_login(client: AsyncClient, username: str):
    with patch("backend.app.api.auth.authenticate_user", return_value=False):
        return await client.post(
            "/api/auth/login", json={"username": username, "password": "wrong"}
        )


@pytest.mark.asyncio
async def test_refresh_requires_csrf_header():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await _login(client, "csrfuser")
        # Valid cookies but no CSRF header -> 403.
        denied = await client.post("/api/auth/refresh")
        assert denied.status_code == 403
        # Header matching the csrf_token cookie -> 200.
        allowed = await client.post("/api/auth/refresh", headers=_csrf_headers(client))
        assert allowed.status_code == 200
        assert allowed.json()["expires_in"] > 0


@pytest.mark.asyncio
async def test_refresh_rejects_mismatched_csrf():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await _login(client, "csrfmismatch")
        denied = await client.post(
            "/api/auth/refresh", headers={"X-CSRF-Token": "forged-value"}
        )
        assert denied.status_code == 403


@pytest.mark.asyncio
async def test_logout_requires_csrf_header():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await _login(client, "logoutuser")
        # Valid session but no CSRF header -> 403, session survives.
        denied = await client.post("/api/auth/logout")
        assert denied.status_code == 403
        me = await client.get("/api/auth/me")
        assert me.status_code == 200
        # Header matching the csrf_token cookie -> 200.
        allowed = await client.post("/api/auth/logout", headers=_csrf_headers(client))
        assert allowed.status_code == 200


@pytest.mark.asyncio
async def test_login_throttle_per_user_ip():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for _ in range(5):
            response = await _failed_login(client, "root")
            assert response.status_code == 401
        throttled = await _failed_login(client, "root")
        assert throttled.status_code == 429
        assert "retry-after" in throttled.headers


@pytest.mark.asyncio
async def test_login_throttle_per_user_isolation():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # root burns most of its own budget...
        for _ in range(4):
            assert (await _failed_login(client, "root")).status_code == 401
        # ...without touching testuser's budget, and vice versa.
        assert (await _failed_login(client, "testuser")).status_code == 401
        for _ in range(4):
            assert (await _failed_login(client, "testuser")).status_code == 401
        assert (await _failed_login(client, "testuser")).status_code == 429
        # root still has exactly one attempt left (5th), then trips too.
        assert (await _failed_login(client, "root")).status_code == 401
        throttled = await _failed_login(client, "root")
        assert throttled.status_code == 429
        assert "retry-after" in throttled.headers


@pytest.mark.asyncio
async def test_login_throttle_ip_wide_bucket():
    # Rotating usernames must not dodge the throttle: an IP-wide bucket
    # (30 attempts / 300 s) trips even when every per-user bucket is fresh.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for i in range(30):
            response = await _failed_login(client, f"iphammer{i}")
            assert response.status_code == 401
        throttled = await _failed_login(client, "iphammer30")
        assert throttled.status_code == 429
        assert "retry-after" in throttled.headers
