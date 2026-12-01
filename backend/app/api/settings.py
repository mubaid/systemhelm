from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import EnvConfigUpdateRequest, EnvConfigUpdateResponse
from backend.app.services import settings as settings_service
from backend.app.dependencies import requires_admin

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/env")
def get_env_config(_admin: str = Depends(requires_admin)):
    return settings_service.get_env_config()


@router.put("/env", response_model=EnvConfigUpdateResponse)
def update_env_config(body: EnvConfigUpdateRequest, _admin: str = Depends(requires_admin)):
    try:
        result = settings_service.update_env_config(body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result
