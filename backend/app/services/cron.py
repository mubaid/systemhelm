import os
import pwd
import re
import signal
import subprocess
import threading
import time
from backend.app.schemas import CronEntry


CRON_SPECIAL = {"@reboot", "@yearly", "@annually", "@monthly", "@weekly", "@daily", "@midnight", "@hourly"}

# Serializes the list->build->write read-modify-write sequences in
# add/update/delete/toggle. Cron never uses seteuid (unlike file_manager, cf.
# Gate 2c _EUID_LOCK), so a plain intra-process module lock is sufficient —
# there is exactly one crontab writer (this service) per process.
_cron_lock = threading.Lock()

# Shape-only validation for the 5 time fields (Gate 5c B26). Each field must
# look like a cron field: "*" | "*/step" | digits with "," "/" "-" combos.
# SCOPE NOTE (deliberate): regex-only, no range checking — e.g. minute "99"
# passes here and is left for `crontab` itself to reject at write time.
_FIELD_RE = re.compile(r"^(\*|(\*/\d+)|[\d,/-]+)$")


def _validate_schedule(minute: str, hour: str, day: str, month: str, weekday: str) -> str | None:
    """Return an error message for a bad schedule, or None when valid.

    A minute holding an @-special (the shape list_cron_jobs produces for
    special entries: minute="@daily", other fields empty) skips field checks.
    """
    if minute in CRON_SPECIAL:
        return None
    for label, value in (
        ("minute", minute),
        ("hour", hour),
        ("day", day),
        ("month", month),
        ("weekday", weekday),
    ):
        if not _FIELD_RE.match(value):
            return f"Invalid {label} field: {value!r}"
    return None


def _parse_crontab_output(output: str) -> list[dict]:
    entries = []
    pending_comment = ""
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            pending_comment = ""
            continue
        if stripped.startswith("#"):
            inner = stripped[1:].strip()
            parts = inner.split(None, 5)
            if len(parts) == 6 and not parts[0].startswith("#"):
                entries.append({"minute": parts[0], "hour": parts[1], "day": parts[2], "month": parts[3], "weekday": parts[4], "command": parts[5], "disabled": True, "comment": pending_comment})
                pending_comment = ""
            elif len(parts) >= 2 and parts[0] in CRON_SPECIAL:
                cmd = inner[len(parts[0]):].strip()
                entries.append({"special": parts[0], "command": cmd, "disabled": True, "comment": pending_comment})
                pending_comment = ""
            else:
                txt = stripped.lstrip("#").strip()
                pending_comment = f"{pending_comment} {txt}".strip() if pending_comment else txt
            continue
        if stripped in CRON_SPECIAL or any(stripped.startswith(s + " ") for s in CRON_SPECIAL):
            parts = stripped.split(None, 1)
            if len(parts) == 2:
                entries.append({"special": parts[0], "command": parts[1], "disabled": False, "comment": pending_comment})
            pending_comment = ""
        else:
            parts = stripped.split(None, 5)
            if len(parts) == 6:
                entries.append({"minute": parts[0], "hour": parts[1], "day": parts[2], "month": parts[3], "weekday": parts[4], "command": parts[5], "disabled": False, "comment": pending_comment})
            pending_comment = ""
    return entries


def list_cron_jobs() -> list[CronEntry]:
    result = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        if "no crontab" in result.stderr.lower():
            return []
        return []
    parsed = _parse_crontab_output(result.stdout)
    entries = []
    for i, p in enumerate(parsed):
        if "special" in p:
            entries.append(CronEntry(
                index=i,
                minute=p["special"],
                hour="",
                day="",
                month="",
                weekday="",
                command=p["command"],
                enabled=not p["disabled"],
                comment=p.get("comment", ""),
            ))
        else:
            entries.append(CronEntry(
                index=i,
                minute=p["minute"],
                hour=p["hour"],
                day=p["day"],
                month=p["month"],
                weekday=p["weekday"],
                command=p["command"],
                enabled=not p["disabled"],
                comment=p.get("comment", ""),
            ))
    return entries


def _build_crontab(entries: list[dict]) -> str:
    lines = []
    for e in entries:
        if e.get("comment"):
            lines.append(f"# {e['comment']}")
        special = e.get("special")
        if special:
            line = f"{special} {e['command']}"
        else:
            line = f"{e['minute']} {e['hour']} {e['day']} {e['month']} {e['weekday']} {e['command']}"
        if e.get("disabled"):
            line = f"# {line}"
        lines.append(line)
    lines.append("")
    return "\n".join(lines)


def _write_crontab(content: str) -> dict:
    result = subprocess.run(["crontab", "-"], input=content, capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Failed to write crontab"}
    return {"status": "ok", "message": "Crontab updated"}


def add_cron_job(minute: str, hour: str, day: str, month: str, weekday: str, command: str, comment: str = "") -> dict:
    error = _validate_schedule(minute, hour, day, month, weekday)
    if error:
        return {"status": "error", "message": error}
    with _cron_lock:
        entries = list_cron_jobs()
        entry_data = {"minute": minute, "hour": hour, "day": day, "month": month, "weekday": weekday, "command": command, "disabled": False, "comment": comment}
        entries_raw = []
        for e in entries:
            entries_raw.append({
                "minute": e.minute, "hour": e.hour, "day": e.day, "month": e.month,
                "weekday": e.weekday, "command": e.command, "disabled": not e.enabled,
                "comment": e.comment,
                "special": e.minute if e.minute in CRON_SPECIAL else None,
            })
        entries_raw.append(entry_data)
        return _write_crontab(_build_crontab(entries_raw))


def update_cron_job(index: int, minute: str, hour: str, day: str, month: str, weekday: str, command: str, comment: str = "") -> dict:
    error = _validate_schedule(minute, hour, day, month, weekday)
    if error:
        return {"status": "error", "message": error}
    with _cron_lock:
        entries = list_cron_jobs()
        if index < 0 or index >= len(entries):
            return {"status": "error", "message": f"Entry {index} not found"}
        raw_entries = []
        for e in entries:
            raw_entries.append({
                "minute": e.minute, "hour": e.hour, "day": e.day, "month": e.month,
                "weekday": e.weekday, "command": e.command, "disabled": not e.enabled,
                "comment": e.comment,
                "special": e.minute if e.minute in CRON_SPECIAL else None,
            })
        entry = raw_entries[index]
        entry["minute"] = minute
        entry["hour"] = hour
        entry["day"] = day
        entry["month"] = month
        entry["weekday"] = weekday
        entry["command"] = command
        entry["comment"] = comment
        return _write_crontab(_build_crontab(raw_entries))


def delete_cron_job(index: int) -> dict:
    with _cron_lock:
        entries = list_cron_jobs()
        if index < 0 or index >= len(entries):
            return {"status": "error", "message": f"Entry {index} not found"}
        raw_entries = []
        for i, e in enumerate(entries):
            if i == index:
                continue
            raw_entries.append({
                "minute": e.minute, "hour": e.hour, "day": e.day, "month": e.month,
                "weekday": e.weekday, "command": e.command, "disabled": not e.enabled,
                "comment": e.comment,
                "special": e.minute if e.minute in CRON_SPECIAL else None,
            })
        return _write_crontab(_build_crontab(raw_entries))


def toggle_cron_job(index: int, enabled: bool) -> dict:
    with _cron_lock:
        entries = list_cron_jobs()
        if index < 0 or index >= len(entries):
            return {"status": "error", "message": f"Entry {index} not found"}
        raw_entries = []
        for i, e in enumerate(entries):
            entry_data = {
                "minute": e.minute, "hour": e.hour, "day": e.day, "month": e.month,
                "weekday": e.weekday, "command": e.command,
                "disabled": not (enabled if i == index else e.enabled),
                "comment": e.comment,
                "special": e.minute if e.minute in CRON_SPECIAL else None,
            }
            raw_entries.append(entry_data)
        return _write_crontab(_build_crontab(raw_entries))


def run_cron_job(index: int, username: str) -> dict:
    """Run a cron job's command immediately as the logged-in user.

    Demotes from root to the requesting user (same pattern as the web
    terminal) so the command executes with that user's privileges.
    Raises ValueError if the entry does not exist or has no command.
    """
    entries = list_cron_jobs()
    if index < 0 or index >= len(entries):
        raise ValueError(f"Entry {index} not found")
    command = entries[index].command
    if not command.strip():
        raise ValueError("Cron job has an empty command")
    try:
        pw = pwd.getpwnam(username)
    except KeyError:
        raise ValueError(f"User '{username}' not found on this system")
    uid, gid, home = pw.pw_uid, pw.pw_gid, pw.pw_dir

    def _preexec() -> None:
        # New process group so a timeout can kill the command AND its
        # children (same isolation as script execution).
        os.setsid()
        # Drop privileges when running as root (production service runs
        # as root; in dev the euid is already the user and there is
        # nothing to drop).
        if os.geteuid() == 0:
            os.setgid(gid)
            try:
                os.initgroups(username, gid)
            except (OSError, PermissionError):
                pass
            os.setuid(uid)
        try:
            os.chdir(home)
        except OSError:
            pass

    env = dict(os.environ)
    env.update({"USER": username, "LOGNAME": username, "HOME": home, "SHELL": "/bin/bash"})

    start = time.monotonic()
    process = subprocess.Popen(
        ["bash", "-c", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        preexec_fn=_preexec,
    )
    try:
        stdout, stderr = process.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                stdout, stderr = process.communicate()
        except (ProcessLookupError, OSError):
            stdout, stderr = process.communicate()
        duration_ms = (time.monotonic() - start) * 1000
        return {
            "command": command,
            "executed_as": username,
            "stdout": stdout,
            "stderr": (stderr + "\n[Timed out after 60s — process killed]").strip(),
            "returncode": -1,
            "duration_ms": round(duration_ms, 1),
        }
    duration_ms = (time.monotonic() - start) * 1000
    return {
        "command": command,
        "executed_as": username,
        "stdout": stdout,
        "stderr": stderr,
        "returncode": process.returncode,
        "duration_ms": round(duration_ms, 1),
    }
