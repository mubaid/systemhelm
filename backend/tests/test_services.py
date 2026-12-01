from unittest.mock import patch
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.core.auth import create_access_token
from backend.app.schemas import ServiceInfo
from datetime import timedelta


def _get_auth_headers():
    token, _ = create_access_token("testuser", expires_delta=timedelta(hours=1))
    return {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5252"}


@pytest.mark.asyncio
async def test_list_services_returns_401_without_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/services")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_services_returns_services_with_auth():
    with patch("backend.app.api.services.list_services") as mock_list:
        mock_list.return_value = [ServiceInfo(name="ssh", description="OpenBSD Secure Shell", state="active", sub_state="running")]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/services", headers=_get_auth_headers())
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["name"] == "ssh"


@pytest.mark.asyncio
async def test_control_service_error_returns_400():
    with patch("backend.app.api.services.control_service") as mock_ctrl:
        mock_ctrl.return_value = {"status": "error", "message": "Unit nonexistent.service not found"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/services/nonexistent/control",
                headers=_get_auth_headers(),
                json={"action": "start"},
            )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_control_service_unauthorized():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/services/cron/control", json={"action": "restart"})
    assert response.status_code == 401
