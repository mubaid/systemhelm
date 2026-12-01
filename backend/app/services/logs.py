import subprocess
import re
from backend.app.schemas import LogEntry

_DANGEROUS_GREP_PATTERNS = re.compile(r'[\\(){}\[\]|*+?^$]')


def get_logs(unit: str = "", priority: str = "", search: str = "", lines: int = 100, boot: str = "") -> list[LogEntry]:
    cmd = ["journalctl", "--no-pager", "--output=short-iso", "-n", str(lines)]
    if unit:
        cmd.extend(["-u", unit])
    if priority:
        prio_map = {"emerg": "0", "alert": "1", "crit": "2", "err": "3", "error": "3", "warning": "4", "warn": "4", "notice": "5", "info": "6", "debug": "7"}
        p = prio_map.get(priority.lower(), priority)
        cmd.extend(["-p", p])
    if boot:
        if boot == "current":
            cmd.append("-b")
        else:
            cmd.extend(["-b", boot])
    if search:
        # Reject regex metacharacters to prevent ReDoS
        if _DANGEROUS_GREP_PATTERNS.search(search):
            cmd.extend(["--grep", re.escape(search)])
        else:
            cmd.extend(["--grep", search])

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if result.returncode != 0:
        return []

    entries = []
    for line in result.stdout.strip().splitlines():
        match = re.match(r"^(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(.*)$", line)
        if match:
            entries.append(LogEntry(
                timestamp=match.group(1),
                hostname=match.group(2),
                unit=match.group(3),
                priority=match.group(4),
                message=match.group(5),
            ))
    return entries


def get_log_units() -> list[str]:
    result = subprocess.run(
        ["journalctl", "--no-pager", "-F", "_SYSTEMD_UNIT"],
        capture_output=True, text=True, timeout=10
    )
    if result.returncode != 0:
        return []
    return sorted([u for u in result.stdout.strip().splitlines() if u])


def get_log_boots() -> list[dict]:
    result = subprocess.run(
        ["journalctl", "--no-pager", "--list-boots"],
        capture_output=True, text=True, timeout=10
    )
    if result.returncode != 0:
        return []
    boots = []
    for line in result.stdout.strip().splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 4:
            boots.append({
                "id": parts[0],
                "boot_index": parts[0],
                "first": parts[1],
                "last": parts[2],
                "hostname": parts[3] if len(parts) > 3 else "",
            })
    return boots
