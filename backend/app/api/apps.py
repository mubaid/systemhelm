from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import AppUninstallRequest
from backend.app.services.apps import list_apps, uninstall_app
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/apps", tags=["apps"])


@router.get("")
def get_apps(_username: str = Depends(get_current_user)):
    return list_apps()


@router.post("/uninstall")
def uninstall_app_endpoint(
    body: AppUninstallRequest,
    _username: str = Depends(requires_admin),
):
    result = uninstall_app(body.name)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result
