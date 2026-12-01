from fastapi import APIRouter, Depends
from backend.app.schemas import StorageInfo, SmartDeviceInfo
from backend.app.services.storage import get_storage_info
from backend.app.services.smart import get_smart_info
from backend.app.dependencies import get_current_user

router = APIRouter(prefix="/api/storage", tags=["storage"])


@router.get("", response_model=StorageInfo)
def get_storage(_username: str = Depends(get_current_user)):
    return get_storage_info()


@router.get("/smart", response_model=list[SmartDeviceInfo])
def get_smart(_username: str = Depends(get_current_user)):
    return get_smart_info()
