from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import TimerInfo
from backend.app.services.timers import list_timers, trigger_timer, enable_timer, disable_timer
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/timers", tags=["timers"])


@router.get("", response_model=list[TimerInfo])
def get_timers(_username: str = Depends(get_current_user)):
    return list_timers()


@router.post("/{unit:path}/trigger")
def trigger_timer_route(unit: str, _admin: str = Depends(requires_admin)):
    result = trigger_timer(unit)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/{unit:path}/enable")
def enable_timer_route(unit: str, _admin: str = Depends(requires_admin)):
    result = enable_timer(unit)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/{unit:path}/disable")
def disable_timer_route(unit: str, _admin: str = Depends(requires_admin)):
    result = disable_timer(unit)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result
