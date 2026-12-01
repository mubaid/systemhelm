from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from backend.app.services.app_store import list_catalog, install_app
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/store", tags=["store"])


class InstallRequest(BaseModel):
    id: str


@router.get("")
def get_catalog(_username: str = Depends(get_current_user)):
    return list_catalog()


@router.post("/install")
def install_app_endpoint(
    body: InstallRequest,
    _username: str = Depends(requires_admin),
):
    result = install_app(body.id)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result
