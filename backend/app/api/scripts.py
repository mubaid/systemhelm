from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import ScriptInfo, ScriptCreate, ScriptUpdate, ScriptExecutionResult
from backend.app.services import scripts as scripts_service
from backend.app.dependencies import requires_admin

router = APIRouter(prefix="/api/scripts", tags=["scripts"])


@router.get("", response_model=list[ScriptInfo])
def get_scripts(_admin: str = Depends(requires_admin)):
    return scripts_service.list_scripts()


@router.post("", response_model=ScriptInfo, status_code=201)
def create_script(body: ScriptCreate, _admin: str = Depends(requires_admin)):
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Script name cannot be empty")
    if not body.script.strip():
        raise HTTPException(status_code=400, detail="Script content cannot be empty")
    result = scripts_service.create_script(body.name, body.script)
    if isinstance(result, dict) and result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/{script_id}", response_model=ScriptInfo)
def get_script(script_id: str, _admin: str = Depends(requires_admin)):
    script = scripts_service.get_script(script_id)
    if script is None:
        raise HTTPException(status_code=404, detail="Script not found")
    return script


@router.put("/{script_id}", response_model=ScriptInfo)
def update_script(script_id: str, body: ScriptUpdate, _admin: str = Depends(requires_admin)):
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Script name cannot be empty")
    if not body.script.strip():
        raise HTTPException(status_code=400, detail="Script content cannot be empty")
    script = scripts_service.update_script(script_id, body.name, body.script)
    if isinstance(script, dict) and script.get("status") == "error":
        raise HTTPException(status_code=400, detail=script["message"])
    if script is None:
        raise HTTPException(status_code=404, detail="Script not found")
    return script


@router.delete("/{script_id}", status_code=204)
def delete_script(script_id: str, _admin: str = Depends(requires_admin)):
    if not scripts_service.delete_script(script_id):
        raise HTTPException(status_code=404, detail="Script not found")


@router.post("/{script_id}/execute", response_model=ScriptExecutionResult)
def execute_script(script_id: str, _admin: str = Depends(requires_admin)):
    try:
        return scripts_service.execute_script(script_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Script not found")
