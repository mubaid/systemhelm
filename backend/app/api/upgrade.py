from fastapi import APIRouter, Depends
from backend.app.schemas import AppVersion, UpgradeInfo
from backend.app.services import upgrade as upgrade_service
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/app", tags=["app"])


@router.get("/version", response_model=AppVersion)
def get_version(_username: str = Depends(get_current_user)):
    info = upgrade_service.check_for_updates()
    return AppVersion(
        current=info["current"],
        latest=info["latest"],
        update_available=info["update_available"],
        release_notes=info["release_notes"],
        release_date=info["release_date"],
    )


@router.post("/upgrade", response_model=UpgradeInfo)
def upgrade_app(_admin: str = Depends(requires_admin)):
    result = upgrade_service.start_upgrade_detached()
    return UpgradeInfo(**result)


@router.get("/upgrade/progress", response_model=UpgradeInfo)
def upgrade_progress(_admin: str = Depends(requires_admin)):
    result = upgrade_service.get_upgrade_progress()
    return UpgradeInfo(**result)
