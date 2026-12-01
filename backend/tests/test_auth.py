import time

from unittest.mock import patch
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.core.auth import create_access_token, verify_token
from backend.app.services import state_db
from backend.app.services import token_store as ts


def _set_entry_expiry(raw: str, expires_at: float, absolute_expires_at: float):
    token_hash = ts._hash_token(raw)
    with state_db.write_tx() as conn:
        conn.execute(
            "UPDATE refresh_tokens SET expires_at = ?, absolute_expires_at = ? "
            "WHERE token_hash = ?",
            (expires_at, absolute_expires_at, token_hash),
        )


@pytest.mark.asyncio
async def test_login_success():
    with patch("backend.app.api.auth.authenticate_user", return_value=True):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/auth/login", json={"username": "testuser", "password": "secret"})
    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 1800


@pytest.mark.asyncio
async def test_login_failure():
    with patch("backend.app.api.auth.authenticate_user", return_value=False):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/auth/login", json={"username": "testuser", "password": "wrong"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_me_with_valid_token():
    token, _ = create_access_token("testuser", expires_delta=timedelta(hours=1))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["username"] == "testuser"


@pytest.mark.asyncio
async def test_me_without_token():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/auth/me")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_me_with_invalid_token():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/auth/me", headers={"Authorization": "Bearer invalid.token.here"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_me_with_expired_token():
    token, _ = create_access_token("testuser", expires_delta=timedelta(seconds=-1))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_token_verification():
    token, _ = create_access_token("testuser", expires_delta=timedelta(hours=1))
    payload = verify_token(token)
    assert payload is not None
    assert payload["sub"] == "testuser"


def test_token_verification_invalid():
    assert verify_token("garbage") is None


def test_refresh_token_sliding_and_absolute_preserved():
    raw = ts.issue_refresh_token("alice")
    user, absolute = ts.consume_refresh_token(raw)
    assert user == "alice"
    assert absolute is not None
    # Rotation must preserve the original absolute ceiling, not grant a fresh one.
    raw2 = ts.issue_refresh_token("alice", absolute_expires_at=absolute)
    with state_db.read_conn() as conn:
        row = conn.execute(
            "SELECT absolute_expires_at FROM refresh_tokens WHERE token_hash = ?",
            (ts._hash_token(raw2),),
        ).fetchone()
    assert row is not None
    assert row["absolute_expires_at"] == absolute


def test_refresh_token_idle_expired():
    raw = ts.issue_refresh_token("bob")
    # Past the 24h idle window but still within absolute ceiling.
    _set_entry_expiry(raw, time.time() - 10, time.time() + 100000)
    user, absolute = ts.consume_refresh_token(raw)
    assert user is None
    assert absolute is None


def test_refresh_token_absolute_expired():
    raw = ts.issue_refresh_token("carol")
    # Past the 30d absolute cap (active user still forced out).
    _set_entry_expiry(raw, time.time() + 100000, time.time() - 10)
    user, absolute = ts.consume_refresh_token(raw)
    assert user is None
    assert absolute is None


def test_refresh_token_legacy_without_absolute_still_valid():
    raw = ts.issue_refresh_token("dave")
    token_hash = ts._hash_token(raw)
    created_at = time.time() - 3600
    with state_db.write_tx() as conn:
        conn.execute(
            "UPDATE refresh_tokens SET created_at = ?, expires_at = ?, absolute_expires_at = 0 "
            "WHERE token_hash = ?",
            (created_at, time.time() + 3600, token_hash),
        )
    user, carried = ts.consume_refresh_token(raw)
    assert user == "dave"
    assert carried == pytest.approx(created_at + ts.REFRESH_ABSOLUTE_MAX)


@pytest.mark.asyncio
async def test_refresh_rotates_without_regression():
    with patch("backend.app.api.auth.authenticate_user", return_value=True):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            login = await client.post("/api/auth/login", json={"username": "testuser", "password": "secret"})
            assert login.status_code == 200
            assert login.cookies.get("refresh_token")
            # Session endpoints require the CSRF header (matches csrf cookie).
            def csrf():
                return {"X-CSRF-Token": client.cookies.get("csrf_token")}
            # First refresh rotates the token.
            r1 = await client.post("/api/auth/refresh", headers=csrf())
            assert r1.status_code == 200
            # Second refresh still works against the rotated token.
            r2 = await client.post("/api/auth/refresh", headers=csrf())
            assert r2.status_code == 200
            assert r2.json()["expires_in"] > 0


def _set_cookie_attrs(response, name: str) -> str:
    for raw in response.headers.get_list("set-cookie"):
        if raw.startswith(name + "="):
            return raw
    raise AssertionError(f"Set-Cookie for {name!r} not found")


@pytest.mark.asyncio
async def test_next_day_session_recovers_via_refresh():
    """Simulates returning to the browser after the access cookie expired.

    The fresh page load sends no (or an expired) api_token, so /me answers
    401 — but the long-lived refresh cookie must still yield a new session so
    the frontend's refresh-then-retry can keep the user signed in.
    """
    # NOTE: distinct username — login is rate-limited per username (5/300s).
    with patch("backend.app.api.auth.authenticate_user", return_value=True):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            login = await client.post("/api/auth/login", json={"username": "morninguser", "password": "secret"})
            assert login.status_code == 200
            refresh_token = login.cookies.get("refresh_token")
            csrf_token = login.cookies.get("csrf_token")
            assert refresh_token

    # Fresh browser state: access cookie gone, only the refresh cookie left.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as morning:
        me = await morning.get("/api/auth/me")
        assert me.status_code == 401
        refreshed = await morning.post(
            "/api/auth/refresh",
            headers={
                "Cookie": f"refresh_token={refresh_token}; csrf_token={csrf_token}",
                "X-CSRF-Token": csrf_token,
            },
        )
        assert refreshed.status_code == 200
        assert refreshed.json()["expires_in"] > 0
        # The rotated access cookie restores the session (frontend retry path).
        me_again = await morning.get("/api/auth/me")
        assert me_again.status_code == 200
        assert me_again.json()["username"] == "morninguser"


@pytest.mark.asyncio
async def test_cookie_lifetimes_match_token_lifetimes():
    """Locks the lifetime contract the frontend relies on.

    api_token Max-Age must equal the JWT lifetime (expires_in) and the
    refresh cookie must outlive it (absolute window) while staying scoped to
    the refresh endpoint. A mismatch here silently logs users out.
    """
    from backend.app.schemas import settings

    # NOTE: distinct username — login is rate-limited per username (5/300s).
    with patch("backend.app.api.auth.authenticate_user", return_value=True):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            login = await client.post("/api/auth/login", json={"username": "cookieuser", "password": "secret"})
            assert login.status_code == 200
            expires_in = login.json()["expires_in"]

    access = _set_cookie_attrs(login, "api_token")
    assert f"Max-Age={expires_in}" in access
    assert "HttpOnly" in access
    assert "Path=/" in access

    refresh = _set_cookie_attrs(login, "refresh_token")
    assert f"Max-Age={settings.refresh_absolute_days * 24 * 3600}" in refresh
    assert "HttpOnly" in refresh
    assert "Path=/api/auth/refresh" in refresh
    assert int(refresh.split("Max-Age=")[1].split(";")[0]) > expires_in

    csrf = _set_cookie_attrs(login, "csrf_token")
    assert "HttpOnly" not in csrf  # JS must be able to read it for the header


@pytest.mark.asyncio
async def test_consumed_refresh_token_cannot_be_reused():
    """Rotation is single-use: replaying an old refresh token is rejected."""
    # NOTE: distinct username — login is rate-limited per username (5/300s).
    with patch("backend.app.api.auth.authenticate_user", return_value=True):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            login = await client.post("/api/auth/login", json={"username": "replayuser", "password": "secret"})
            assert login.status_code == 200
            old_refresh = login.cookies.get("refresh_token")
            old_csrf = login.cookies.get("csrf_token")
            first = await client.post(
                "/api/auth/refresh", headers={"X-CSRF-Token": old_csrf}
            )
            assert first.status_code == 200

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as attacker:
        replay = await attacker.post(
            "/api/auth/refresh",
            headers={
                "Cookie": f"refresh_token={old_refresh}; csrf_token={old_csrf}",
                "X-CSRF-Token": old_csrf,
            },
        )
        assert replay.status_code == 401
