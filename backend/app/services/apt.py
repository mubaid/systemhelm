import asyncio
from contextlib import contextmanager
import fcntl
import json
import os
import re
import subprocess
import time

from backend.app.schemas import AptUpdateStatus, AptPackage
from backend.app.services import job_supervisor
from backend.app.services.observability import emit_event, metrics

UPGRADE_STATE_FILE = "/tmp/systemhelm-apt-upgrade-state.json"
APT_LINE_IDLE_TIMEOUT = 300.0  # Watchdog: kill hung apt-get if silent for 5 min


def _resolve_apt_lock_file() -> str:
    if os.environ.get("SYSTEMHELM_ENV") == "test":
        state_dir = os.environ.get("SYSTEMHELM_STATE_DIR", "/tmp/systemhelm-test-state")
        return os.path.join(state_dir, "apt-upgrade.lock")
    return "/var/lib/systemhelm/apt-upgrade.lock"


APT_UPGRADE_LOCK_FILE = _resolve_apt_lock_file()

_apt_upgrade_lock = asyncio.Lock()

_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9.+\-]*$")

_NONINTERACTIVE_DPKG_OPTS = [
    "-o", "Dpkg::Options::=--force-confdef",
    "-o", "Dpkg::Options::=--force-confold",
]


def _noninteractive_env() -> dict[str, str]:
    env = os.environ.copy()
    env["DEBIAN_FRONTEND"] = "noninteractive"
    env["NEEDRESTART_MODE"] = "a"
    return env


def _validate_package_name(name: str) -> bool:
    return bool(_PKG_RE.match(name)) and len(name) < 256


@contextmanager
def _cross_worker_apt_lock():
    """Non-blocking cross-worker flock to eliminate TOCTOU races across Gunicorn workers."""
    lock_path = _resolve_apt_lock_file()
    parent = os.path.dirname(lock_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    lock_f = open(lock_path, "w")
    acquired = False
    try:
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except (BlockingIOError, OSError):
            acquired = False
        yield acquired
    finally:
        if acquired:
            try:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            lock_f.close()
        except OSError:
            pass


def _write_upgrade_state(state: dict):
    try:
        tmp_path = f"{UPGRADE_STATE_FILE}.{os.getpid()}.tmp"
        with open(tmp_path, "w") as f:
            json.dump(state, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, UPGRADE_STATE_FILE)
    except OSError as exc:
        metrics.record_state_error("apt_state")
        emit_event("apt_state_write_error", level="ERROR", error=str(exc))


def _read_upgrade_state() -> dict:
    try:
        with open(UPGRADE_STATE_FILE, "r") as f:
            state = json.load(f)
        if state.get("running"):
            elapsed = time.time() - state.get("started_at", 0)
            if elapsed > 3600:
                state["running"] = False
                _write_upgrade_state(state)
        return state
    except (OSError, json.JSONDecodeError):
        return {}


def check_apt_lock() -> dict:
    lock_paths = ["/var/lib/dpkg/lock-frontend", "/var/lib/dpkg/lock", "/var/cache/apt/archives/lock"]
    lock_pids = []
    for lock_path in lock_paths:
        try:
            result = subprocess.run(
                ["fuser", lock_path],
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0 and result.stdout.strip():
                pids = result.stdout.strip().split()
                lock_pids.extend(pids)
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
    if lock_pids:
        pids = list(set(lock_pids))
        proc_info = []
        for pid in pids:
            try:
                with open(f"/proc/{pid.strip().rstrip(':')}/cmdline", "r") as f:
                    cmdline = f.read().replace("\x00", " ")
                proc_info.append({"pid": pid.strip().rstrip(":"), "command": cmdline[:200]})
            except (OSError, FileNotFoundError):
                pass
        return {"locked": True, "processes": proc_info}
    return {"locked": False, "processes": []}


def check_updates() -> AptUpdateStatus:
    raw = subprocess.run(
        ["bash", "-c", "apt list --upgradable 2>/dev/null"],
        capture_output=True, text=True, timeout=60,
    )
    packages = _parse_apt_upgradable(raw.stdout)
    return AptUpdateStatus(update_available=len(packages), packages=packages)


def _parse_apt_upgradable(output: str) -> list[AptPackage]:
    packages = []
    for line in output.strip().split("\n"):
        if not line or line.startswith("Listing"):
            continue
        match = re.match(r"^(.+)/\S+\s+(\S+)\s+(\S+)", line)
        if match:
            packages.append(AptPackage(
                name=match.group(1),
                current_version=match.group(2),
                candidate_version=match.group(3),
            ))
    return packages


def run_update() -> dict:
    lock_state = check_apt_lock()
    if lock_state["locked"]:
        return {"status": "error", "message": "Another apt/dpkg process is running. Please wait for it to finish."}
    result = subprocess.run(
        ["bash", "-c", "apt-get update 2>&1"],
        capture_output=True, text=True, timeout=300, env=_noninteractive_env(),
    )
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "apt-get update failed"}
    return {"status": "ok", "message": "Package lists updated"}


def run_upgrade() -> dict:
    return _run_upgrade_internal([])


def _format_lock_holders(lock_state: dict) -> str:
    procs = lock_state.get("processes", [])
    if not procs:
        return "unknown processes"
    return ", ".join(
        f"PID {p.get('pid', '?')} ({(p.get('command') or 'unknown').strip() or 'unknown'})"
        for p in procs
    )


def _locked_error(lock_state: dict) -> dict:
    holders = _format_lock_holders(lock_state)
    return {
        "status": "error",
        "message": (
            f"Cannot proceed: the apt/dpkg lock is held by {holders}. "
            "Please wait for these processes to finish."
        ),
    }


def _run_upgrade_internal(selected_packages: list[str]) -> dict:
    with _cross_worker_apt_lock() as acquired:
        if not acquired:
            return {"status": "error", "message": "Another SystemHelm apt upgrade is already running."}
        lock_state = check_apt_lock()
        if lock_state["locked"]:
            return _locked_error(lock_state)
        dpkg_fix = _fix_dpkg_state()
        if isinstance(dpkg_fix, dict):
            return dpkg_fix
        if dpkg_fix.returncode != 0:
            return {"status": "error", "message": f"dpkg was interrupted: {dpkg_fix.stderr.strip() or dpkg_fix.stdout.strip()}"}
        if selected_packages:
            for pkg in selected_packages:
                if not _validate_package_name(pkg):
                    return {"status": "error", "message": f"Invalid package name: {pkg}"}
            cmd = ["apt-get", "install", "-y", "--only-upgrade", *_NONINTERACTIVE_DPKG_OPTS, *selected_packages]
        else:
            cmd = ["apt-get", "upgrade", "-y", *_NONINTERACTIVE_DPKG_OPTS]
        job_id = job_supervisor.start_job(
            "apt_upgrade",
            detail=",".join(selected_packages) if selected_packages else "all",
        )
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=600, env=_noninteractive_env(),
            )
        except subprocess.TimeoutExpired:
            job_supervisor.finish_job(job_id, status="timeout", detail="apt-get timed out after 600s")
            return {"status": "error", "message": "apt upgrade timed out after 600s"}
        if result.returncode != 0:
            err = result.stderr.strip() or "apt upgrade failed"
            job_supervisor.finish_job(job_id, status="failed", detail=err)
            return {"status": "error", "message": err}
        output = result.stdout + result.stderr
        upgraded = len(re.findall(r"^\d+ upgraded", output, re.MULTILINE))
        job_supervisor.finish_job(job_id, status="ok", detail=f"{upgraded} packages upgraded")
        return {"status": "ok", "message": f"{upgraded} packages upgraded"}


def _fix_dpkg_state():
    """Repair interrupted dpkg state — fail closed when the apt lock is held."""
    lock_state = check_apt_lock()
    if lock_state["locked"]:
        return _locked_error(lock_state)
    result = subprocess.run(
        ["bash", "-c", "dpkg --configure -a 2>&1"],
        capture_output=True, text=True, timeout=120, env=_noninteractive_env(),
    )
    if result.returncode != 0 and "locked" in (result.stdout + result.stderr).lower():
        return _locked_error(check_apt_lock())
    return result


async def _upgrade_stream_async_internal(selected_packages: list[str]):
    """Non-blocking async SSE generator for apt-get upgrades."""
    with _cross_worker_apt_lock() as acquired:
        if not acquired:
            yield f"data: {json.dumps({'done': True, 'returncode': 1, 'total': 0, 'error': 'Another SystemHelm apt upgrade is already running.'})}\n\n"
            return

        lock_state = await asyncio.to_thread(check_apt_lock)
        if lock_state["locked"]:
            error = _locked_error(lock_state)["message"]
            yield f"data: {json.dumps({'done': True, 'returncode': 1, 'total': 0, 'error': error})}\n\n"
            return

        dpkg_fix = await asyncio.to_thread(_fix_dpkg_state)
        if isinstance(dpkg_fix, dict):
            yield f"data: {json.dumps({'done': True, 'returncode': 1, 'total': 0, 'error': dpkg_fix['message']})}\n\n"
            return
        if dpkg_fix.stdout.strip():
            for line in dpkg_fix.stdout.strip().split("\n"):
                yield f"data: {json.dumps({'line': line, 'current': 0, 'total': 0})}\n\n"
        if dpkg_fix.returncode != 0:
            yield f"data: {json.dumps({'done': True, 'returncode': dpkg_fix.returncode, 'total': 0, 'error': f'dpkg --configure -a failed: {dpkg_fix.stderr.strip()}'})}\n\n"
            return

        if selected_packages:
            for pkg in selected_packages:
                if not _validate_package_name(pkg):
                    yield f"data: {json.dumps({'done': True, 'returncode': 1, 'total': 0, 'error': f'Invalid package name: {pkg}'})}\n\n"
                    return
            cmd = ["apt-get", "install", "-y", "--only-upgrade", *_NONINTERACTIVE_DPKG_OPTS, *selected_packages]
        else:
            cmd = ["apt-get", "upgrade", "-y", *_NONINTERACTIVE_DPKG_OPTS]

        state = {"running": True, "started_at": time.time(), "packages": selected_packages}
        await asyncio.to_thread(_write_upgrade_state, state)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=_noninteractive_env(),
        )
        job_id = await asyncio.to_thread(
            job_supervisor.start_job,
            "apt_upgrade",
            proc.pid,
            ",".join(selected_packages) if selected_packages else "all",
        )
        total = 0
        current = 0
        finished_normally = False
        timed_out = False
        try:
            assert proc.stdout is not None
            while True:
                try:
                    raw_line = await asyncio.wait_for(
                        proc.stdout.readline(), timeout=APT_LINE_IDLE_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    timed_out = True
                    yield f"data: {json.dumps({'done': True, 'returncode': 124, 'total': total, 'error': f'apt-get produced no output for {int(APT_LINE_IDLE_TIMEOUT)}s (watchdog timeout)'})}\n\n"
                    break
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip()
                if not line:
                    continue
                await asyncio.to_thread(job_supervisor.heartbeat_job, job_id, line[:200])
                pkg_match = re.match(r"^(?:Setting up|Preparing to unpack)\s+(\S+)", line)
                if pkg_match:
                    current += 1
                elif " newly upgraded, " in line or " upgraded, " in line:
                    match = re.match(r"^(\d+)", line)
                    if match:
                        total = int(match.group(1))
                yield f"data: {json.dumps({'line': line, 'current': current, 'total': total})}\n\n"
            if not timed_out:
                await proc.wait()
                finished_normally = True
        finally:
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except (asyncio.TimeoutError, Exception):
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    try:
                        await proc.wait()
                    except Exception:
                        pass
            ret = proc.returncode if proc.returncode is not None else -1
            if timed_out:
                await asyncio.to_thread(
                    job_supervisor.finish_job,
                    job_id,
                    "timeout",
                    f"apt-get silent for {int(APT_LINE_IDLE_TIMEOUT)}s",
                )
            elif finished_normally and ret == 0:
                await asyncio.to_thread(
                    job_supervisor.finish_job, job_id, "ok", f"returncode=0 total={total}"
                )
            else:
                await asyncio.to_thread(
                    job_supervisor.finish_job,
                    job_id,
                    "failed",
                    f"returncode={ret} (disconnected={not finished_normally})",
                )
            await asyncio.to_thread(
                _write_upgrade_state,
                {
                    "running": False,
                    "started_at": state["started_at"],
                    "finished_at": time.time(),
                    "returncode": ret,
                    "total": total,
                },
            )
            if finished_normally:
                yield f"data: {json.dumps({'done': True, 'returncode': ret, 'total': total})}\n\n"


def get_upgrade_status() -> dict:
    state = _read_upgrade_state()
    lock = check_apt_lock()
    if state.get("running"):
        state["lock_held"] = lock["locked"]
        return state
    if lock["locked"]:
        return {"running": True, "lock_held": True, "processes": lock["processes"]}
    return state if state else {"running": False}


async def upgrade_stream_async():
    async with _apt_upgrade_lock:
        async for item in _upgrade_stream_async_internal([]):
            yield item


async def upgrade_selected_stream_async(selected_packages: list[str]):
    async with _apt_upgrade_lock:
        async for item in _upgrade_stream_async_internal(selected_packages):
            yield item
