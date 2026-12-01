from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from backend.app.schemas import ContainerControlRequest, ImagePullRequest
from backend.app.services.docker import (
    list_containers, control_container, get_container_logs_stream,
    get_container_stats, get_container_inspect, list_images,
    pull_image, remove_image, list_networks, list_volumes
)
from backend.app.dependencies import requires_admin
from backend.app.services import stream_guard

router = APIRouter(prefix="/api/docker", tags=["docker"])


@router.get("/containers")
def get_containers(_admin: str = Depends(requires_admin)):
    return list_containers()


@router.get("/containers/stats")
def get_containers_stats(_admin: str = Depends(requires_admin)):
    return get_container_stats()


@router.post("/containers/{name}/control")
def control_container_endpoint(name: str, body: ContainerControlRequest, _admin: str = Depends(requires_admin)):
    result = control_container(name, body.action)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/containers/{name}/logs/stream")
async def stream_container_logs(
    name: str,
    lines: int = Query(100, ge=10, le=500),
    admin: str = Depends(requires_admin),
):
    if not stream_guard.acquire(admin):
        raise HTTPException(
            status_code=429,
            detail="Too many open streams (max 3 per user). Close another stream and retry.",
        )
    # Sync generator (Popen readline) is iterated in a worker thread; the
    # guard wrapper closes it on disconnect so the service-level try/finally
    # terminates the Popen, then releases the slot.
    return StreamingResponse(
        stream_guard.guarded_sync_stream(admin, get_container_logs_stream(name, lines)),
        media_type="text/event-stream"
    )


@router.get("/containers/{name}/inspect")
def inspect_container(name: str, _admin: str = Depends(requires_admin)):
    info = get_container_inspect(name)
    if info is None:
        raise HTTPException(status_code=404, detail=f"Container '{name}' not found")
    return info


@router.get("/images")
def get_images(_admin: str = Depends(requires_admin)):
    return list_images()


@router.post("/images/pull")
def pull_image_endpoint(body: ImagePullRequest, _admin: str = Depends(requires_admin)):
    result = pull_image(body.image, body.tag)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.delete("/images/{name}")
def remove_image_endpoint(name: str, _admin: str = Depends(requires_admin)):
    result = remove_image(name)
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/networks")
def get_networks(_admin: str = Depends(requires_admin)):
    return list_networks()


@router.get("/volumes")
def get_volumes(_admin: str = Depends(requires_admin)):
    return list_volumes()
