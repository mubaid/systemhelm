import signal
import psutil
from backend.app.schemas import ProcessInfo


def list_processes() -> list[ProcessInfo]:
    processes = []
    for proc in psutil.process_iter(["pid", "username", "cpu_percent", "memory_percent", "cmdline", "create_time"]):
        try:
            info = proc.info
            cmdline = info.get("cmdline") or []
            command = " ".join(cmdline) if cmdline else proc.name()
            processes.append(ProcessInfo(
                pid=info["pid"],
                user=info.get("username") or "unknown",
                cpu_percent=min(info.get("cpu_percent", 0.0) or 0.0, 100.0),
                memory_percent=info.get("memory_percent", 0.0) or 0.0,
                command=command,
                create_time=info.get("create_time", 0.0) or 0.0,
            ))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    processes.sort(key=lambda p: p.cpu_percent, reverse=True)
    return processes[:100]


def kill_process(pid: int, expected_create_time: float = 0.0) -> dict:
    if pid < 2:
        return {"status": "error", "message": "Cannot kill protected PID"}
    try:
        proc = psutil.Process(pid)
        if expected_create_time > 0:
            actual_create_time = proc.create_time()
            if abs(actual_create_time - expected_create_time) > 1.0:
                return {"status": "error", "message": f"Process {pid} has changed since listed (possible PID reuse). Refresh and try again."}
        proc.send_signal(signal.SIGTERM)
        return {"status": "ok", "message": f"SIGTERM sent to process {pid}"}
    except psutil.NoSuchProcess:
        return {"status": "error", "message": f"Process {pid} not found"}
    except psutil.AccessDenied:
        return {"status": "error", "message": f"Permission denied for process {pid}"}
