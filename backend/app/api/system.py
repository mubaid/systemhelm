import asyncio
import json
import time
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from backend.app.schemas import SystemStatsResponse, SystemInfo, DiskIOResponse
from backend.app.services.system import get_system_stats, get_system_info, get_disk_io
from backend.app.services import stream_guard
from backend.app.dependencies import get_current_user

router = APIRouter(prefix="/api/system", tags=["system"])

SYSTEM_STREAM_ABSOLUTE_TIMEOUT = 3600.0
SYSTEM_STREAM_POLL_INTERVAL = 5.0


@router.get("/stats", response_model=SystemStatsResponse)
def system_stats(_username: str = Depends(get_current_user)):
    return get_system_stats()


@router.get("/info", response_model=SystemInfo)
def system_info(_username: str = Depends(get_current_user)):
    return get_system_info()


async def build_system_event_stream(
    poll_interval: float = SYSTEM_STREAM_POLL_INTERVAL,
    absolute_timeout: float = SYSTEM_STREAM_ABSOLUTE_TIMEOUT,
):
    start = time.monotonic()
    try:
        while True:
            if time.monotonic() - start >= absolute_timeout:
                break
            stats = await asyncio.to_thread(get_system_stats)
            data = {
                "cpu_percent": stats.cpu_percent,
                "cpu_temp": stats.cpu_temp,
                "ram_total": stats.ram_total,
                "ram_used": stats.ram_used,
                "ram_percent": stats.ram_percent,
                "swap_total": stats.swap_total,
                "swap_used": stats.swap_used,
                "swap_percent": stats.swap_percent,
                "disk_total": stats.disk_total,
                "disk_used": stats.disk_used,
                "disk_percent": stats.disk_percent,
                "uptime_seconds": stats.uptime_seconds,
            }
            yield f"data: {json.dumps(data)}\n\n"
            await asyncio.sleep(poll_interval)
    except asyncio.CancelledError:
        pass


@router.get("/stream")
async def system_stream(username: str = Depends(get_current_user)):
    if not stream_guard.acquire(username):
        raise HTTPException(
            status_code=429,
            detail="Too many open streams (max 3 per user). Close another stream and retry.",
        )

    return StreamingResponse(
        stream_guard.guarded_stream(username, build_system_event_stream()),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/disk-io", response_model=DiskIOResponse)
def disk_io(_username: str = Depends(get_current_user)):
    return get_disk_io()
