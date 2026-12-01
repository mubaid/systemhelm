from pathlib import Path
from datetime import timedelta
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.core.auth import create_access_token
from backend.app.services import settings as settings_service

TEST_ENV_PATH = Path("/tmp/.systemhelm-test-env")


def _clean_env():
    if TEST_ENV_PATH.exists():
        TEST_ENV_PATH.unlink()


def _write_env(content: str):
    TEST_ENV_PATH.write_text(content)


@pytest.fixture(autouse=True)
def clean_test_env():
    _clean_env()
    yield
    _clean_env()


@pytest.mark.asyncio
async def test_get_env_returns_401_without_auth():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/settings/env")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_env_returns_403_for_non_admin():
    token, _ = create_access_token("nonadmin", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/settings/env", headers=headers)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_get_env_returns_config_for_admin():
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/settings/env", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert "fields" in data
    assert "values" in data
    assert "env_path" in data
    assert len(data["fields"]) == 9


@pytest.mark.asyncio
async def test_get_env_masks_jwt_secret():
    _write_env("SYSTEMHELM_JWT_SECRET=super-secret-value-here\n")
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/settings/env", headers=headers)
    assert response.status_code == 200
    assert response.json()["values"]["SYSTEMHELM_JWT_SECRET"] == ""


@pytest.mark.asyncio
async def test_update_env_returns_403_for_non_admin():
    token, _ = create_access_token("nonadmin", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"allowed_origin": "http://test"})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_update_env_validates_bad_token_minutes():
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"access_token_minutes": -5})
    assert response.status_code == 400
    assert "at least 1 minute" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_update_env_validates_bad_browse_root():
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"browse_root": "relative/path"})
    assert response.status_code == 400
    assert "absolute path" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_update_env_validates_bad_origin():
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"allowed_origin": "not-a-url"})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_update_env_preserves_unrelated_vars():
    _write_env("# My comment\nOTHER_VAR=keep_this\nSYSTEMHELM_ALLOWED_ORIGIN=http://old\n")
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"allowed_origin": "http://new"})
    assert response.status_code == 200
    content = TEST_ENV_PATH.read_text()
    assert "OTHER_VAR=keep_this" in content
    assert "# My comment" in content
    assert "SYSTEMHELM_ALLOWED_ORIGIN=http://new" in content


@pytest.mark.asyncio
async def test_update_env_reports_restart_required():
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"allowed_origin": "http://example.com"})
    assert response.status_code == 200
    data = response.json()
    assert data["restart_required"] is True
    assert len(data["changed_keys"]) > 0


@pytest.mark.asyncio
async def test_update_env_no_changes_returns_ok():
    _write_env("SYSTEMHELM_ALLOWED_ORIGIN=http://localhost:5173\n")
    with patch.object(settings_service.settings, "allowed_origin", "http://localhost:5173"):
        token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
        headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.put("/api/settings/env", headers=headers, json={"allowed_origin": "http://localhost:5173"})
    assert response.status_code == 200
    data = response.json()
    assert data["changed_keys"] == []
    assert data["restart_required"] is False


@pytest.mark.asyncio
async def test_update_env_short_jwt_secret_rejected():
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"jwt_secret": "short"})
    assert response.status_code == 400
    assert "16 characters" in response.json()["detail"]


@pytest.mark.asyncio
async def test_update_env_blank_jwt_secret_skipped():
    _write_env("SYSTEMHELM_JWT_SECRET=existing-secret\n")
    token, _ = create_access_token("root", expires_delta=timedelta(hours=1))
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put("/api/settings/env", headers=headers, json={"jwt_secret": ""})
    assert response.status_code == 200
    data = response.json()
    assert "SYSTEMHELM_JWT_SECRET" not in data["changed_keys"]


def test_parse_env_file_preserves_comments():
    _write_env("# Comment\nKEY=value\n\n# Another\nOTHER=thing\n")
    parsed = settings_service._parse_env_file(TEST_ENV_PATH)
    assert parsed == {"KEY": "value", "OTHER": "thing"}


def test_write_env_file_appends_missing_keys():
    _write_env("# Existing\nOTHER_VAR=keep\n")
    settings_service._write_env_file(TEST_ENV_PATH, {"SYSTEMHELM_ALLOWED_ORIGIN": "http://test"})
    content = TEST_ENV_PATH.read_text()
    assert "OTHER_VAR=keep" in content
    assert "SYSTEMHELM_ALLOWED_ORIGIN=http://test" in content
    assert "# SystemHelm managed settings" in content


def test_write_env_file_updates_in_place():
    _write_env("SYSTEMHELM_ALLOWED_ORIGIN=http://old\n")
    settings_service._write_env_file(TEST_ENV_PATH, {"SYSTEMHELM_ALLOWED_ORIGIN": "http://new"})
    content = TEST_ENV_PATH.read_text()
    assert "SYSTEMHELM_ALLOWED_ORIGIN=http://new" in content
    lines = content.strip().splitlines()
    managed_lines = [line for line in lines if "SYSTEMHELM_ALLOWED_ORIGIN" in line]
    assert len(managed_lines) == 1


def test_default_repo_url_points_to_mubaid(monkeypatch):
    # Regression test: the default repo URL once contained a typo (mubaidr/).
    from backend.app.schemas import Settings
    monkeypatch.delenv("SYSTEMHELM_REPO_URL", raising=False)
    assert "mubaid/" in Settings().repo_url
