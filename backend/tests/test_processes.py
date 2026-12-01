from unittest.mock import patch, MagicMock
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.core.auth import create_access_token
from datetime import timedelta


def _get_auth_headers():
    token, _ = create_access_token("testuser", expires_delta=timedelta(hours=1))
    return {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5252"}


@pytest.mark.asyncio
async def test_list_processes_returns_401_without_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/processes")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_processes_returns_processes_with_auth():
    with patch("backend.app.api.processes.list_processes") as mock_list:
        mock_list.return_value = [MagicMock(
            pid=1234, user="root", cpu_percent=15.0, memory_percent=2.5, command="/usr/bin/python3",
        )]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/processes", headers=_get_auth_headers())
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["pid"] == 1234


@pytest.mark.asyncio
async def test_kill_process_pid_less_than_2():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/processes/kill",
            headers=_get_auth_headers(),
            json={"pid": 1},
        )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_kill_process_unauthorized():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/processes/kill", json={"pid": 100})
    assert response.status_code == 401
