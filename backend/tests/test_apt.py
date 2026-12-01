from unittest.mock import patch
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.core.auth import create_access_token
from backend.app.schemas import AptUpdateStatus, AptPackage
from datetime import timedelta


def _get_auth_headers():
    token, _ = create_access_token("testuser", expires_delta=timedelta(hours=1))
    return {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5252"}


@pytest.mark.asyncio
async def test_check_updates_returns_401_without_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/apt/updates")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_check_updates_returns_status_with_auth():
    with patch("backend.app.api.apt.check_updates") as mock_check:
        mock_check.return_value = AptUpdateStatus(
            update_available=1,
            packages=[AptPackage(name="curl", current_version="7.88.1", candidate_version="7.88.2")],
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/apt/updates", headers=_get_auth_headers())
    assert response.status_code == 200
    data = response.json()
    assert data["update_available"] == 1


@pytest.mark.asyncio
async def test_run_update_unauthorized():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/apt/update")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_run_upgrade_unauthorized():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/apt/upgrade")
    assert response.status_code == 401
