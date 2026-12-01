import subprocess
from fastapi import APIRouter, Depends, HTTPException
from backend.app.dependencies import requires_admin

router = APIRouter(prefix="/api/power", tags=["power"])


@router.post("/shutdown")
def shutdown(_admin: str = Depends(requires_admin)):
    try:
        subprocess.run(["systemctl", "poweroff"], timeout=10)
        return {"status": "ok", "message": "Shutting down..."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to shutdown: {e}")


@router.post("/reboot")
def reboot(_admin: str = Depends(requires_admin)):
    try:
        subprocess.run(["systemctl", "reboot"], timeout=10)
        return {"status": "ok", "message": "Rebooting..."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to reboot: {e}")
