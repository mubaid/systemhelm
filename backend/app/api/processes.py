from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import ProcessInfo, ProcessKillRequest
from backend.app.services.processes import list_processes, kill_process
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/processes", tags=["processes"])


@router.get("", response_model=list[ProcessInfo])
def get_processes(_username: str = Depends(get_current_user)):
    return list_processes()


@router.post("/kill")
def kill_process_endpoint(body: ProcessKillRequest, _admin: str = Depends(requires_admin)):
    result = kill_process(body.pid, body.create_time)
    if result["status"] == "error":
        status_code = 400 if "protected" in result["message"].lower() or "permission" in result["message"].lower() else 404
        raise HTTPException(status_code=status_code, detail=result["message"])
    return result
