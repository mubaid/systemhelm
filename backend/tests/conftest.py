import os
os.environ.setdefault("SYSTEMHELM_ENV", "test")
os.environ.setdefault("SYSTEMHELM_BROWSE_ROOT", "/tmp")
os.environ.setdefault("SYSTEMHELM_ADMIN_USERS", "root,testuser")

import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app


@pytest.fixture
def async_client():
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")
