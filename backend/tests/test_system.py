import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.core.auth import create_access_token
from datetime import timedelta


def _get_auth_headers():
    token, _ = create_access_token("testuser", expires_delta=timedelta(hours=1))
    return {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5252"}


@pytest.mark.asyncio
async def test_system_stats_returns_401_without_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/system/stats")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_system_stats_returns_200_with_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/system/stats", headers=_get_auth_headers())
    assert response.status_code == 200
    data = response.json()
    assert "cpu_percent" in data
    assert "ram_total" in data
    assert "disk_total" in data
