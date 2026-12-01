from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import CronEntry, CronCreateRequest, CronUpdateRequest, CronToggleRequest, CronRunResult
from backend.app.services.cron import list_cron_jobs, add_cron_job, update_cron_job, delete_cron_job, toggle_cron_job, run_cron_job
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/cron", tags=["cron"])


@router.get("", response_model=list[CronEntry])
def get_cron_jobs(_username: str = Depends(get_current_user)):
    return list_cron_jobs()


@router.post("")
def create_cron_job(body: CronCreateRequest, _username: str = Depends(requires_admin)):
    result = add_cron_job(body.minute, body.hour, body.day, body.month, body.weekday, body.command, body.comment)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.put("/{index}")
def update_cron_job_entry(index: int, body: CronUpdateRequest, _username: str = Depends(requires_admin)):
    result = update_cron_job(index, body.minute, body.hour, body.day, body.month, body.weekday, body.command, body.comment)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/{index}")
def delete_cron_job_entry(index: int, _username: str = Depends(requires_admin)):
    result = delete_cron_job(index)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.patch("/{index}/toggle")
def toggle_cron_job_entry(index: int, body: CronToggleRequest, _username: str = Depends(requires_admin)):
    result = toggle_cron_job(index, body.enabled)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/{index}/run", response_model=CronRunResult)
def run_cron_job_entry(index: int, username: str = Depends(requires_admin)):
    try:
        return run_cron_job(index, username)
    except ValueError as e:
        status_code = 404 if "not found" in str(e) else 400
        raise HTTPException(status_code=status_code, detail=str(e))
