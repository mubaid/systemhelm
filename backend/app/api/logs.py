from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from backend.app.schemas import LogEntry
from backend.app.services.logs import get_logs, get_log_units, get_log_boots
from backend.app.services import stream_guard
from backend.app.dependencies import get_current_user
import asyncio
import json
import time

router = APIRouter(prefix="/api/logs", tags=["logs"])

# Idle stream (no new entries) ends after 600 s; every stream ends after 3600 s.
LOGS_IDLE_TIMEOUT = 600.0
LOGS_ABSOLUTE_TIMEOUT = 3600.0
LOGS_POLL_INTERVAL = 3.0


@router.get("", response_model=list[LogEntry])
def get_system_logs(
    unit: str = Query(""),
    priority: str = Query(""),
    search: str = Query(""),
    lines: int = Query(100, ge=10, le=2000),
    boot: str = Query(""),
    _username: str = Depends(get_current_user),
):
    return get_logs(unit=unit, priority=priority, search=search, lines=lines, boot=boot)


@router.get("/units")
def get_log_units_route(_username: str = Depends(get_current_user)):
    return get_log_units()


@router.get("/boots")
def get_log_boots_route(_username: str = Depends(get_current_user)):
    return get_log_boots()


async def build_logs_event_stream(
    unit: str = "",
    priority: str = "",
    search: str = "",
    lines: int = 50,
    poll_interval: float = LOGS_POLL_INTERVAL,
    idle_timeout: float = LOGS_IDLE_TIMEOUT,
    absolute_timeout: float = LOGS_ABSOLUTE_TIMEOUT,
):
    """Async SSE generator: polls journald without blocking the event loop.

    Compares serialized payloads rather than entry count so streams keep
    emitting once journalctl hits its ``lines`` cap (e.g., 50 entries).
    """
    last_payload: str | None = None
    start = time.monotonic()
    last_new = start
    while True:
        now = time.monotonic()
        if now - start >= absolute_timeout:
            break
        if now - last_new >= idle_timeout:
            break
        entries = await asyncio.to_thread(
            get_logs, unit=unit, priority=priority, search=search, lines=lines
        )
        if entries:
            data = [e.model_dump() for e in entries]
            payload = json.dumps(data, sort_keys=True)
            if payload != last_payload:
                yield f"data: {json.dumps(data)}\n\n"
                last_payload = payload
                last_new = time.monotonic()
        await asyncio.sleep(poll_interval)


@router.get("/stream")
async def stream_logs(
    unit: str = Query(""),
    priority: str = Query(""),
    search: str = Query(""),
    lines: int = Query(50, ge=10, le=500),
    username: str = Depends(get_current_user),
):
    if not stream_guard.acquire(username):
        raise HTTPException(
            status_code=429,
            detail="Too many open streams (max 3 per user). Close another stream and retry.",
        )
    inner = build_logs_event_stream(unit=unit, priority=priority, search=search, lines=lines)
    return StreamingResponse(
        stream_guard.guarded_stream(username, inner), media_type="text/event-stream"
    )
