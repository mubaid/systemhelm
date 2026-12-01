import fcntl
import json
import logging
import os
import shlex
import subprocess
import threading
import time
from datetime import datetime, timezone
import httpx
from pathlib import Path
from backend.app.schemas import settings
from backend.app.services import job_supervisor

logger = logging.getLogger(__name__)

_VERSION_CACHE_TTL = 300.0
_version_cache_lock = threading.Lock()
_version_cache: tuple[float, tuple[str, str, str] | None] | None = None


UPGRADE_LOCK = "/var/lib/systemhelm/upgrade.lock"
UPGRADE_PROGRESS = "/var/lib/systemhelm/upgrade-progress.json"
UPGRADE_LOG = "/var/lib/systemhelm/upgrade.log"
UPGRADE_STATUS = "/var/lib/systemhelm/upgrade-status"

_ALREADY_RUNNING = "An upgrade is already running"
_UNDETERMINED = "Upgrade finished with undetermined result — see upgrade log"

# In-process handle for the lock file. Keeping the fd open keeps the
# flock(LOCK_EX) held for the whole upgrade so a second worker process
# fails its non-blocking lock attempt (single-flight across workers).
# Closed again when the upgrade is reaped in get_upgrade_progress().
_lock_fd = None


def get_current_version() -> str:
    return settings.app_version


def get_latest_version() -> tuple[str, str, str] | None:
    global _version_cache
    now = time.monotonic()
    with _version_cache_lock:
        if _version_cache is not None and (now - _version_cache[0]) < _VERSION_CACHE_TTL:
            return _version_cache[1]
    result: tuple[str, str, str] | None = None
    try:
        repo = settings.repo_url
        api_url = repo.replace("github.com", "api.github.com/repos") + "/releases/latest"
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(api_url, headers={"Accept": "application/vnd.github+json"})
            if resp.status_code == 200:
                data = resp.json()
                version = data.get("tag_name", "").lstrip("v")
                notes = data.get("body", "")[:1000]
                date = data.get("published_at", "")
                result = (version, notes, date)
    except Exception as e:
        logger.warning("Failed to fetch latest version: %s", e)
    with _version_cache_lock:
        _version_cache = (time.monotonic(), result)
    return result


def check_for_updates() -> dict:
    current = get_current_version()
    latest = get_latest_version()
    if latest:
        version, notes, date = latest
        try:
            curr_parts = [int(x) for x in current.split(".")]
            latest_parts = [int(x) for x in version.split(".")]
            update_available = latest_parts > curr_parts
        except Exception:
            update_available = version != current
        return {
            "current": current,
            "latest": version,
            "update_available": update_available,
            "release_notes": notes,
            "release_date": date,
        }
    return {
        "current": current,
        "latest": None,
        "update_available": False,
        "release_notes": "",
        "release_date": "",
    }


def _read_progress_record() -> dict | None:
    try:
        return json.loads(Path(UPGRADE_PROGRESS).read_text())
    except (OSError, ValueError):
        return None


def _reap_exit_code(pid: int) -> tuple[bool, int | None]:
    """Non-blocking child reap. Never raises.

    Returns (reaped, exit_code). (False, None) means the child is still
    running. (True, None) means the pid is not our child (another worker
    spawned it, or it was already reaped) — liveness must then be
    decided with os.kill(pid, 0).
    """
    try:
        waited, status = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True, None
    except OSError:
        return True, None
    if waited == 0:
        return False, None
    try:
        return True, os.waitstatus_to_exitcode(status)
    except Exception:
        return True, None


def _is_pid_running(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    reaped, code = _reap_exit_code(pid)
    if not reaped:
        return True
    if code is not None:
        return False
    # Not our child: fall back to signal-0 liveness probe.
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _release_lock() -> None:
    global _lock_fd
    if _lock_fd is not None:
        try:
            _lock_fd.close()
        except OSError:
            pass
        _lock_fd = None
    try:
        os.unlink(UPGRADE_LOCK)
    except OSError:
        pass


def _cleanup_finished() -> None:
    _release_lock()
    for _path in (UPGRADE_PROGRESS, UPGRADE_STATUS):
        try:
            os.unlink(_path)
        except OSError:
            pass


def _read_status_sidecar() -> int | None:
    """Exit code recorded by the wrapper. Works from any worker.

    Returns None when the sidecar is absent or unparsable (wrapper has
    not finished yet, or was SIGKILLed before writing it).
    """
    try:
        text = Path(UPGRADE_STATUS).read_text().strip()
    except OSError:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _signal_alive(pid: int) -> bool:
    """Pure signal-0 liveness probe (no waitpid side effects)."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _log_tail(log_path: str, lines: int = 20) -> str:
    try:
        with open(log_path, errors="replace") as f:
            return "".join(f.readlines()[-lines:]).strip()
    except OSError:
        return ""


def start_upgrade_detached() -> dict:
    """Spawn upgrade.sh in the background. Never blocks the caller."""
    global _lock_fd
    current = get_current_version()
    install_dir = Path(settings.install_dir)
    upgrade_script = install_dir / "upgrade.sh"
    if not upgrade_script.exists():
        return {
            "status": "error",
            "message": "Upgrade script not found. Please reinstall.",
            "current_version": current,
            "new_version": None,
        }
    # Cross-process fast path: a live pid in the progress file means an
    # upgrade is running even if our lock fd/table entry is gone.
    record = _read_progress_record()
    if record and _is_pid_running(record.get("pid")):
        return {
            "status": "error",
            "message": _ALREADY_RUNNING,
            "current_version": current,
            "new_version": None,
        }
    try:
        Path(UPGRADE_LOCK).parent.mkdir(parents=True, exist_ok=True)
        lock_file = open(UPGRADE_LOCK, "w")
    except OSError as e:
        return {
            "status": "error",
            "message": f"Upgrade error: {str(e)[:500]}",
            "current_version": current,
            "new_version": None,
        }
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, OSError):
        lock_file.close()
        return {
            "status": "error",
            "message": _ALREADY_RUNNING,
            "current_version": current,
            "new_version": None,
        }
    try:
        log_file = open(UPGRADE_LOG, "w")
    except OSError as e:
        lock_file.close()
        try:
            os.unlink(UPGRADE_LOCK)
        except OSError:
            pass
        return {
            "status": "error",
            "message": f"Upgrade error: {str(e)[:500]}",
            "current_version": current,
            "new_version": None,
        }
    # Drop any stale sidecar from a previous run so a fresh poll can never
    # read a previous upgrade's exit code.
    try:
        os.unlink(UPGRADE_STATUS)
    except OSError:
        pass
    # Wrapper records the real exit code in the sidecar file, which
    # outlives the process tree and is readable from any worker. The
    # sidecar write runs for every completion path except SIGKILL of the
    # wrapper itself (untrappable).
    wrapper = (
        f"bash {shlex.quote(str(upgrade_script))}; "
        f"code=$?; echo -n $code > {shlex.quote(UPGRADE_STATUS)}; exit $code"
    )
    try:
        proc = subprocess.Popen(
            ["bash", "-c", wrapper],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            cwd=str(install_dir),
        )
    except Exception as e:
        log_file.close()
        lock_file.close()
        try:
            os.unlink(UPGRADE_LOCK)
        except OSError:
            pass
        return {
            "status": "error",
            "message": f"Upgrade error: {str(e)[:500]}",
            "current_version": current,
            "new_version": None,
        }
    finally:
        # Parent drops its copy of the log fd; the child keeps its own.
        # Never wait on / communicate with the child here.
        log_file.close()
    # Hold the lock for the duration of the upgrade.
    _lock_fd = lock_file
    started_at = datetime.now(timezone.utc).isoformat()
    job_id = job_supervisor.start_job("self_upgrade", pid=proc.pid, detail=f"from {current}")
    try:
        Path(UPGRADE_PROGRESS).write_text(
            json.dumps({
                "pid": proc.pid,
                "started_at": started_at,
                "log": UPGRADE_LOG,
                "job_id": job_id,
            })
        )
    except OSError as e:
        job_supervisor.finish_job(job_id, status="failed", detail=str(e)[:300])
        _release_lock()
        return {
            "status": "error",
            "message": f"Upgrade error: {str(e)[:500]}",
            "current_version": current,
            "new_version": None,
        }
    return {
        "status": "updating",
        "message": "Upgrade started in background",
        "current_version": current,
        "new_version": None,
        "pid": proc.pid,
        "started_at": started_at,
        "log": UPGRADE_LOG,
    }


def get_upgrade_progress() -> dict:
    """Poll a detached upgrade. Cleans lock + progress + sidecar once done.

    Order: (a) sidecar present → finalize by recorded code (any worker);
    (b) pid alive → updating; (c) waitpid reap succeeds (we are the
    parent) → finalize by reaped code; (d) otherwise → fail-closed error.
    """
    current = get_current_version()
    record = _read_progress_record()
    if not record:
        return {
            "status": "ok",
            "message": "No upgrade in progress",
            "current_version": current,
            "new_version": None,
        }
    pid = record.get("pid")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        _cleanup_finished()
        return {
            "status": "error",
            "message": "Upgrade progress record is invalid",
            "current_version": current,
            "new_version": None,
        }
    log_path = record.get("log", UPGRADE_LOG)
    job_id = record.get("job_id", "")
    # (a) Sidecar present: the wrapper finished; the recorded code is
    # authoritative from any worker.
    sidecar_code = _read_status_sidecar()
    if sidecar_code is not None:
        _reap_exit_code(pid)  # hygiene: reap the zombie if it is our child
        tail = _log_tail(log_path)
        settings._version = None
        _cleanup_finished()
        if sidecar_code == 0:
            new_version = get_current_version()
            job_supervisor.finish_job(job_id, status="ok", detail=f"upgraded to {new_version}")
            return {
                "status": "ok",
                "message": tail or "Upgrade completed successfully",
                "current_version": current,
                "new_version": new_version,
            }
        job_supervisor.finish_job(job_id, status="failed", detail=tail or f"exit code {sidecar_code}")
        return {
            "status": "error",
            "message": tail or f"Upgrade failed with exit code {sidecar_code}",
            "current_version": current,
            "new_version": None,
        }
    # (b) No usable sidecar yet: live process → still updating.
    if _signal_alive(pid):
        job_supervisor.heartbeat_job(job_id, pid=pid)
        return {
            "status": "updating",
            "message": "Upgrade in progress",
            "current_version": current,
            "new_version": None,
            "pid": pid,
            "started_at": record.get("started_at"),
            "log": log_path,
        }
    # (c) Dead pid: reap if it is our child to learn the exit code.
    _reaped, reap_code = _reap_exit_code(pid)
    if reap_code is not None:
        tail = _log_tail(log_path)
        settings._version = None
        _cleanup_finished()
        if reap_code == 0:
            new_version = get_current_version()
            job_supervisor.finish_job(job_id, status="ok", detail=f"upgraded to {new_version}")
            return {
                "status": "ok",
                "message": tail or "Upgrade completed successfully",
                "current_version": current,
                "new_version": new_version,
            }
        job_supervisor.finish_job(job_id, status="failed", detail=tail or f"exit code {reap_code}")
        return {
            "status": "error",
            "message": tail or f"Upgrade failed with exit code {reap_code}",
            "current_version": current,
            "new_version": None,
        }
    # (d) Dead, not our child, no sidecar (wrapper SIGKILLed or sidecar
    # unwritten): fail closed — never ok, never stuck updating.
    tail = _log_tail(log_path)
    settings._version = None
    _cleanup_finished()
    message = _UNDETERMINED + (f": {tail}" if tail else "")
    job_supervisor.finish_job(job_id, status="dead_letter", detail=message)
    return {
        "status": "error",
        "message": message,
        "current_version": current,
        "new_version": None,
    }
