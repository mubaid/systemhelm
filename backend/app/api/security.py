from fastapi import APIRouter, Depends
from backend.app.dependencies import get_current_user
from backend.app.schemas import SecurityScanReport
from backend.app.services.security import run_security_scan

router = APIRouter(prefix="/api/security", tags=["security"])


@router.get("/scan", response_model=SecurityScanReport)
def scan_system(_username: str = Depends(get_current_user)):
    return run_security_scan()
