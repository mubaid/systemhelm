import time
import platform
import psutil
from backend.app.schemas import SystemStatsResponse, SystemInfo


def get_system_stats() -> SystemStatsResponse:
    cpu_percent = psutil.cpu_percent(interval=0)
    ram = psutil.virtual_memory()
    swap = psutil.swap_memory()
    disk = psutil.disk_usage("/")

    temps = psutil.sensors_temperatures()
    cpu_temp = None
    if temps:
        for name, entries in temps.items():
            if entries:
                cpu_temp = entries[0].current
                break

    uptime_seconds = time.time() - psutil.boot_time()

    return SystemStatsResponse(
        cpu_percent=cpu_percent,
        cpu_temp=cpu_temp,
        ram_total=ram.total,
        ram_used=ram.used,
        ram_percent=ram.percent,
        swap_total=swap.total,
        swap_used=swap.used,
        swap_percent=swap.percent,
        disk_total=disk.total,
        disk_used=disk.used,
        disk_percent=disk.percent,
        uptime_seconds=uptime_seconds,
    )


def get_system_info() -> SystemInfo:
    return SystemInfo(
        hostname=platform.node(),
        os_name=platform.system(),
        os_version=platform.freedesktop_os_release().get("PRETTY_NAME", ""),
        kernel=platform.release(),
        arch=platform.machine(),
        cpu_model=psutil.cpu_freq().model if hasattr(psutil.cpu_freq(), 'model') else _get_cpu_model(),
        cpu_cores=psutil.cpu_count(logical=True),
        python_version=platform.python_version(),
    )


def get_disk_io():
    counters = psutil.disk_io_counters(perdisk=True)
    devices = []
    total_read = 0
    total_write = 0
    if counters:
        for dev_name, io in sorted(counters.items()):
            if io is None:
                continue
            devices.append({
                "device": dev_name,
                "read_bytes": io.read_bytes,
                "write_bytes": io.write_bytes,
                "read_count": io.read_count,
                "write_count": io.write_count,
                "read_time_ms": io.read_time if hasattr(io, "read_time") else 0,
                "write_time_ms": io.write_time if hasattr(io, "write_time") else 0,
                "busy_time_ms": io.busy_time if hasattr(io, "busy_time") else 0,
            })
            total_read += io.read_bytes
            total_write += io.write_bytes
    return {
        "devices": devices,
        "total_read_bytes": total_read,
        "total_write_bytes": total_write,
    }


def _get_cpu_model() -> str:
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except (FileNotFoundError, OSError):
        pass
    return platform.processor() or "Unknown"
