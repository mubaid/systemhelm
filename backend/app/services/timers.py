import re
import subprocess
from backend.app.schemas import TimerInfo


_UNIT_RE = re.compile(r"^[a-zA-Z0-9@_:.\-]+\.timer$")


def _validate_unit(unit: str) -> str | None:
    if not unit or unit.startswith("-"):
        return f"Invalid timer unit: {unit}"
    if not _UNIT_RE.match(unit):
        return f"Invalid timer unit: {unit}"
    return None


def list_timers() -> list[TimerInfo]:
    result = subprocess.run(
        ["systemctl", "list-timers", "--all", "--no-pager", "--no-legend", "--plain"],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []

    timers = []
    for line in result.stdout.strip().splitlines():
        if not line.strip():
            continue
        parts = line.split(None, 7)
        if len(parts) >= 7:
            timers.append(TimerInfo(
                unit=parts[6],
                description=parts[7] if len(parts) > 7 else "",
                active=parts[3] == "active",
                triggered=_parse_triggered(parts[4]),
                next_trigger=parts[0] if parts[0] != "n/a" else "",
                last_trigger=parts[2] if parts[2] != "n/a" else "",
            ))
    return timers


def _parse_triggered(val: str) -> bool:
    return val not in ("n/a", "")


def trigger_timer(unit: str) -> dict:
    err = _validate_unit(unit)
    if err:
        return {"status": "error", "message": err}
    result = subprocess.run(
        ["systemctl", "start", "--", unit],
        capture_output=True, text=True, timeout=30
    )
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to trigger {unit}"}
    return {"status": "ok", "message": f"Timer {unit} triggered"}


def enable_timer(unit: str) -> dict:
    err = _validate_unit(unit)
    if err:
        return {"status": "error", "message": err}
    result = subprocess.run(
        ["systemctl", "enable", "--now", "--", unit],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to enable {unit}"}
    return {"status": "ok", "message": f"Timer {unit} enabled"}


def disable_timer(unit: str) -> dict:
    err = _validate_unit(unit)
    if err:
        return {"status": "error", "message": err}
    result = subprocess.run(
        ["systemctl", "disable", "--now", "--", unit],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to disable {unit}"}
    return {"status": "ok", "message": f"Timer {unit} disabled"}
