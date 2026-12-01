import subprocess
import json
import pwd
from backend.app.schemas import ServiceInfo


def list_services(username: str = None) -> list[ServiceInfo]:
    result = subprocess.run(
        ["systemctl", "list-units", "--type=service", "--all", "--no-pager", "--no-legend", "--output=json"],
        capture_output=True, text=True, timeout=30,
    )
    services = []
    if result.returncode == 0:
        try:
            units = json.loads(result.stdout)
        except (json.JSONDecodeError, ValueError):
            units = []
        for unit in units:
            unit_name = unit.get("unit", "")
            if not unit_name.endswith(".service"):
                continue
            services.append(ServiceInfo(
                name=unit_name[:-8],
                description=unit.get("description", ""),
                state=unit.get("active", "inactive"),
                sub_state=unit.get("sub", ""),
            ))

    if username:
        user_units = list_user_services(username)
        existing_names = {s.name for s in services}
        for u in user_units:
            if u.name not in existing_names:
                services.append(u)

    return services


def list_user_services(username: str) -> list[ServiceInfo]:
    try:
        pw = pwd.getpwnam(username)
    except KeyError:
        return []

    try:
        runtime_dir = subprocess.run(
            ["loginctl", "show-user", username, "--property=RuntimePath", "--value"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except Exception:
        runtime_dir = ""

    env = {}
    if runtime_dir:
        env["XDG_RUNTIME_DIR"] = runtime_dir
    env["HOME"] = pw.pw_dir
    env["USER"] = username
    env["PATH"] = "/usr/local/bin:/usr/bin:/bin"

    cmd = ["systemctl", "--user", "list-units", "--type=service", "--all", "--no-pager", "--no-legend", "--output=json"]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=15, env=env or None,
            user=pw.pw_uid, group=pw.pw_gid,
        )
    except Exception:
        try:
            result = subprocess.run(
                ["su", "-", username, "-c", "systemctl --user list-units --type=service --all --no-pager --no-legend --output=json"],
                capture_output=True, text=True, timeout=15,
            )
        except Exception:
            return []

    if result.returncode != 0:
        return []
    try:
        units = json.loads(result.stdout)
    except (json.JSONDecodeError, ValueError):
        return []

    services = []
    for unit in units:
        unit_name = unit.get("unit", "")
        if not unit_name.endswith(".service"):
            continue
        services.append(ServiceInfo(
            name=unit_name[:-8],
            description=unit.get("description", ""),
            state=unit.get("active", "inactive"),
            sub_state=unit.get("sub", ""),
        ))
    return services


def get_service_status(name: str, username: str = None) -> ServiceInfo | None:
    result = subprocess.run(
        ["systemctl", "show", f"{name}.service", "--property=Description,ActiveState,SubState,LoadState", "--value"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode == 0:
        lines = result.stdout.strip().split("\n")
        if len(lines) >= 4 and lines[0]:
            return ServiceInfo(
                name=name,
                description=lines[0],
                state=lines[1],
                sub_state=lines[2],
            )

    if username:
        result = _user_systemctl(username, ["show", f"{name}.service", "--property=Description,ActiveState,SubState,LoadState", "--value"])
        if result.get("status") == "ok":
            lines = result["stdout"].strip().split("\n")
            if len(lines) >= 4 and lines[0]:
                return ServiceInfo(
                    name=name,
                    description=lines[0],
                    state=lines[1],
                    sub_state=lines[2],
                )
    return None


def _is_user_service(name: str, username: str) -> bool:
    try:
        pw = pwd.getpwnam(username)
    except KeyError:
        return False
    try:
        runtime_dir = subprocess.run(
            ["loginctl", "show-user", username, "--property=RuntimePath", "--value"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except Exception:
        runtime_dir = ""

    env = {}
    if runtime_dir:
        env["XDG_RUNTIME_DIR"] = runtime_dir
    env["HOME"] = pw.pw_dir
    env["USER"] = username
    env["PATH"] = "/usr/local/bin:/usr/bin:/bin"

    try:
        result = subprocess.run(
            ["systemctl", "--user", "list-unit-files", f"{name}.service", "--no-pager", "--no-legend"],
            capture_output=True, text=True, timeout=30, env=env, user=pw.pw_uid, group=pw.pw_gid,
        )
    except Exception:
        return False

    return result.returncode == 0 and result.stdout.strip() != ""


def _user_systemctl(username: str, args: list[str], timeout: int = 30) -> dict:
    try:
        pw = pwd.getpwnam(username)
    except KeyError:
        return {"status": "error", "message": f"User {username} not found"}

    try:
        runtime_dir = subprocess.run(
            ["loginctl", "show-user", username, "--property=RuntimePath", "--value"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except Exception:
        runtime_dir = ""

    env = {}
    if runtime_dir:
        env["XDG_RUNTIME_DIR"] = runtime_dir
    env["HOME"] = pw.pw_dir
    env["USER"] = username
    env["PATH"] = "/usr/local/bin:/usr/bin:/bin"

    try:
        result = subprocess.run(
            ["systemctl", "--user"] + args,
            capture_output=True, text=True, timeout=timeout,
            env=env, user=pw.pw_uid, group=pw.pw_gid,
        )
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(
                ["systemctl", "--user", "kill", "--signal=SIGKILL"] + args[-1:],
                capture_output=True, text=True, timeout=10,
                env=env, user=pw.pw_uid, group=pw.pw_gid,
            )
        except Exception:
            pass
        return {"status": "error", "message": f"Command timed out after {timeout}s"}
    except Exception:
        return {"status": "error", "message": "Command failed"}

    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Command failed"}
    return {"status": "ok", "stdout": result.stdout.strip()}


ACTION_TIMEOUTS: dict[str, int] = {
    "start": 60,
    "stop": 30,
    "restart": 180,
}

ACTION_LABELS: dict[str, str] = {
    "start": "started",
    "stop": "stopped",
    "restart": "restarted",
}

# Units hosting this API itself. A blocking `systemctl restart/stop` on one of
# these kills the gunicorn worker that spawned it, so the HTTP response is
# never sent and the UI always reports failure — even though the restart
# actually happened. These must be restarted detached (respond first, restart
# after a short delay). Names are stored without the `.service` suffix.
SELF_MANAGED_SERVICES: set[str] = {"systemhelm"}


def _schedule_detached_systemctl(action: str, unit: str, delay_seconds: int = 2) -> bool:
    """Schedule `systemctl <action> <unit>` detached so we can reply first.

    Returns True when the detached helper was spawned. Uses a short sleep so
    the current HTTP response has time to flush before systemd terminates us.
    `start_new_session=True` detaches the helper into its own process group so
    it survives the worker's SIGTERM during the restart/stop.
    """
    try:
        subprocess.Popen(
            ["bash", "-c", f"sleep {int(delay_seconds)}; systemctl {action} {unit}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return True
    except Exception:
        return False


def _normalize_unit(name: str) -> str:
    unit = name.strip()
    if unit.endswith(".service"):
        unit = unit[:-8]
    return unit


def control_service(name: str, action: str, username: str = None) -> dict:
    timeout = ACTION_TIMEOUTS.get(action, 60)
    label = ACTION_LABELS.get(action, f"{action}ed")
    unit_short = _normalize_unit(name)
    unit = f"{unit_short}.service"

    # Self-restart/stop: respond OK immediately, restart detached after delay.
    if unit_short in SELF_MANAGED_SERVICES and action in ("restart", "stop"):
        if _schedule_detached_systemctl(action, unit):
            verb = "restarting" if action == "restart" else "stopping"
            return {"status": "ok", "message": f"Service {unit_short} {verb}... The page will reconnect shortly."}
        return {"status": "error", "message": f"Failed to {action} {name}"}

    if username and _is_user_service(unit_short, username):
        result = _user_systemctl(username, [action, unit], timeout=timeout)
        if result["status"] == "error":
            return result
        return {"status": "ok", "message": f"Service {unit_short} {label} successfully"}

    try:
        result = subprocess.run(
            ["systemctl", action, unit],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(
                ["systemctl", "kill", "--signal=SIGKILL", unit],
                capture_output=True, text=True, timeout=10,
            )
        except Exception:
            pass
        return {"status": "error", "message": f"Service {unit_short} timed out after {timeout}s while {action}ing. Force-killed to prevent blocking."}
    except Exception:
        return {"status": "error", "message": f"Failed to {action} {unit_short}"}

    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or f"Failed to {action} {unit_short}"}
    return {"status": "ok", "message": f"Service {unit_short} {label} successfully"}
