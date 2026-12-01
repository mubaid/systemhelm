import fcntl
import json
import os
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def _resolve_scripts_file() -> Path:
    # Gate 1.5 mechanism: SYSTEMHELM_STATE_DIR wins when set; under
    # SYSTEMHELM_ENV=test default to the isolated test state dir so tests
    # never touch /var/lib.
    if os.environ.get("SYSTEMHELM_ENV") == "test":
        state_dir = os.environ.get("SYSTEMHELM_STATE_DIR", "/tmp/systemhelm-test-state")
        return Path(state_dir) / "scripts.json"
    state_dir = os.environ.get("SYSTEMHELM_STATE_DIR")
    if state_dir:
        return Path(state_dir) / "scripts.json"
    return Path("/var/lib/systemhelm/scripts.json")


SCRIPTS_FILE = _resolve_scripts_file()

# Cap on stored script bodies: 256 KB (measured UTF-8 encoded, same basis as
# the wire format). create/update reject anything larger with an error dict.
_MAX_SCRIPT_BYTES = 262144

# Gate 1.5/3a pattern: module threading lock for intra-process safety plus
# fcntl shared (read) / exclusive (write) locks for cross-process safety —
# production runs 2 gunicorn workers sharing this file.
_scripts_lock = threading.Lock()


def _oversize_error() -> dict:
    return {"status": "error", "message": "Script exceeds 256 KB size limit"}


def _ensure_storage() -> None:
    SCRIPTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not SCRIPTS_FILE.exists():
        SCRIPTS_FILE.write_text("[]")


def _load_scripts() -> list[dict]:
    _ensure_storage()
    with _scripts_lock:
        try:
            with open(SCRIPTS_FILE) as f:
                fcntl.flock(f, fcntl.LOCK_SH)
                try:
                    data = json.load(f)
                finally:
                    fcntl.flock(f, fcntl.LOCK_UN)
        except (json.JSONDecodeError, OSError):
            return []
        if not isinstance(data, list):
            return []
        return data


def _save_scripts(scripts: list[dict]) -> None:
    _ensure_storage()
    with _scripts_lock:
        with open(SCRIPTS_FILE, "r+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                f.seek(0)
                f.truncate()
                json.dump(scripts, f, indent=2)
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


def list_scripts() -> list[dict]:
    return _load_scripts()


def get_script(script_id: str) -> Optional[dict]:
    scripts = _load_scripts()
    for s in scripts:
        if s["id"] == script_id:
            return s
    return None


def create_script(name: str, script: str) -> dict:
    if len(script.encode("utf-8")) > _MAX_SCRIPT_BYTES:
        return _oversize_error()
    now = datetime.now(timezone.utc).isoformat()
    entry = {
        "id": str(uuid.uuid4()),
        "name": name.strip(),
        "script": script,
        "created_at": now,
        "updated_at": now,
    }
    with _scripts_lock:
        _ensure_storage()
        try:
            with open(SCRIPTS_FILE, "r+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    try:
                        scripts = json.load(f)
                    except json.JSONDecodeError:
                        scripts = []
                    if not isinstance(scripts, list):
                        scripts = []
                    scripts.append(entry)
                    f.seek(0)
                    f.truncate()
                    json.dump(scripts, f, indent=2)
                finally:
                    fcntl.flock(f, fcntl.LOCK_UN)
        except OSError:
            return {"status": "error", "message": "Failed to store script"}
    return entry


def update_script(script_id: str, name: str, script: str) -> Optional[dict]:
    if len(script.encode("utf-8")) > _MAX_SCRIPT_BYTES:
        return _oversize_error()
    with _scripts_lock:
        _ensure_storage()
        try:
            with open(SCRIPTS_FILE, "r+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    try:
                        scripts = json.load(f)
                    except json.JSONDecodeError:
                        scripts = []
                    if not isinstance(scripts, list):
                        scripts = []
                    updated = None
                    for s in scripts:
                        if s["id"] == script_id:
                            s["name"] = name.strip()
                            s["script"] = script
                            s["updated_at"] = datetime.now(timezone.utc).isoformat()
                            updated = s
                            break
                    if updated is None:
                        return None
                    f.seek(0)
                    f.truncate()
                    json.dump(scripts, f, indent=2)
                    return updated
                finally:
                    fcntl.flock(f, fcntl.LOCK_UN)
        except OSError:
            return {"status": "error", "message": "Failed to store script"}


def delete_script(script_id: str) -> bool:
    with _scripts_lock:
        _ensure_storage()
        try:
            with open(SCRIPTS_FILE, "r+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    try:
                        scripts = json.load(f)
                    except json.JSONDecodeError:
                        return False
                    if not isinstance(scripts, list):
                        return False
                    kept = [s for s in scripts if s["id"] != script_id]
                    if len(kept) == len(scripts):
                        return False
                    f.seek(0)
                    f.truncate()
                    json.dump(kept, f, indent=2)
                    return True
                finally:
                    fcntl.flock(f, fcntl.LOCK_UN)
        except OSError:
            return False


def execute_script(script_id: str) -> dict:
    entry = get_script(script_id)
    if entry is None:
        raise ValueError("Script not found")

    start = time.monotonic()
    # Use Popen with process group isolation (preexec_fn=os.setsid) so that
    # on timeout we can kill the script AND all its child processes by
    # signalling the entire process group (killpg). This prevents orphaned
    # background processes from consuming resources indefinitely.
    process = subprocess.Popen(
        ["bash", "-c", entry["script"]],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        preexec_fn=os.setsid,
    )
    try:
        stdout, stderr = process.communicate(timeout=60)
        duration_ms = (time.monotonic() - start) * 1000
        return {
            "stdout": stdout,
            "stderr": stderr,
            "returncode": process.returncode,
            "duration_ms": round(duration_ms, 1),
        }
    except subprocess.TimeoutExpired:
        duration_ms = (time.monotonic() - start) * 1000
        stdout = ""
        stderr = ""
        try:
            pgid = os.getpgid(process.pid)
            os.killpg(pgid, signal.SIGTERM)
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(pgid, signal.SIGKILL)
                stdout, stderr = process.communicate()
        except ProcessLookupError:
            stdout, stderr = process.communicate()
        return {
            "stdout": stdout,
            "stderr": stderr,
            "returncode": -1,
            "duration_ms": round(duration_ms, 1),
        }
    except subprocess.SubprocessError as e:
        duration_ms = (time.monotonic() - start) * 1000
        try:
            pgid = os.getpgid(process.pid)
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass
        stdout, stderr = process.communicate()
        return {
            "stdout": stdout,
            "stderr": str(e),
            "returncode": -1,
            "duration_ms": round(duration_ms, 1),
        }
