from fastapi import APIRouter, Depends, HTTPException
from backend.app.schemas import ServiceInfo, ServiceActionRequest
from backend.app.services.services import list_services, get_service_status, control_service
from backend.app.dependencies import get_current_user, requires_admin

router = APIRouter(prefix="/api/services", tags=["services"])


@router.get("", response_model=list[ServiceInfo])
def get_services(username: str = Depends(get_current_user)):
    return list_services(username)


@router.get("/{name}", response_model=ServiceInfo)
def get_service(name: str, username: str = Depends(get_current_user)):
    info = get_service_status(name, username)
    if info is None:
        raise HTTPException(status_code=404, detail=f"Service '{name}' not found")
    return info


@router.post("/{name}/control")
def control_service_endpoint(name: str, body: ServiceActionRequest, username: str = Depends(requires_admin)):
    result = control_service(name, body.action, username)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result
