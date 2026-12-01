from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import StreamingResponse
from backend.app.schemas import AptUpdateStatus
from backend.app.services.apt import (
    check_updates, run_update, run_upgrade, check_apt_lock,
    upgrade_stream_async, upgrade_selected_stream_async, get_upgrade_status,
)
from backend.app.dependencies import get_current_user, requires_admin
from backend.app.services import stream_guard

router = APIRouter(prefix="/api/apt", tags=["apt"])


@router.get("/updates", response_model=AptUpdateStatus)
def get_updates(_username: str = Depends(get_current_user)):
    return check_updates()


@router.post("/update")
def do_update(_admin: str = Depends(requires_admin)):
    return run_update()


@router.post("/upgrade")
def do_upgrade(_admin: str = Depends(requires_admin)):
    return run_upgrade()


@router.get("/upgrade/status")
def get_upgrade_status_endpoint(_username: str = Depends(get_current_user)):
    return get_upgrade_status()


@router.get("/lock")
def check_lock(_username: str = Depends(get_current_user)):
    return check_apt_lock()


@router.get("/upgrade/stream")
async def stream_upgrade(admin: str = Depends(requires_admin)):
    if not stream_guard.acquire(admin):
        raise HTTPException(
            status_code=429,
            detail="Too many open streams (max 3 per user). Close another stream and retry.",
        )
    return StreamingResponse(
        stream_guard.guarded_stream(admin, upgrade_stream_async()),
        media_type="text/event-stream"
    )


@router.get("/upgrade/selected/stream")
async def stream_upgrade_selected(
    packages: str = Query(...),
    admin: str = Depends(requires_admin),
):
    pkg_list = [p.strip() for p in packages.split(",") if p.strip()]
    if not pkg_list:
        raise HTTPException(status_code=400, detail="No packages specified")
    if not stream_guard.acquire(admin):
        raise HTTPException(
            status_code=429,
            detail="Too many open streams (max 3 per user). Close another stream and retry.",
        )
    return StreamingResponse(
        stream_guard.guarded_stream(admin, upgrade_selected_stream_async(pkg_list)),
        media_type="text/event-stream"
    )
