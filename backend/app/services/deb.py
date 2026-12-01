import subprocess
import os
import re


def check_apt_lock() -> dict:
    """Check if apt/dpkg is locked by another process."""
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


def _extract_package_name(deb_path: str) -> str | None:
    """Extract package name from .deb file using dpkg-deb."""
    try:
        result = subprocess.run(
            ["dpkg-deb", "-f", deb_path, "Package"],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    # Fallback: extract from filename
    basename = os.path.basename(deb_path)
    match = re.match(r"^(.+?)_[\d.+]+_", basename)
    if match:
        return match.group(1)
    return None


def install_deb_from_path(deb_path: str) -> dict:
    """Install a .deb package from a local file path.

    Args:
        deb_path: Absolute path to the .deb file on the system.

    Returns:
        dict with status, message, and optional package_name.
    """
    # Check apt/dpkg lock
    lock_state = check_apt_lock()
    if lock_state["locked"]:
        return {"status": "error", "message": "Another apt/dpkg process is running. Please wait for it to finish."}

    # Validate the file exists
    if not os.path.exists(deb_path):
        return {"status": "error", "message": f"File not found: {deb_path}"}

    # Get package name
    package_name = _extract_package_name(deb_path)

    # First, try to fix any interrupted dpkg state
    dpkg_fix = subprocess.run(
        ["bash", "-c", "dpkg --configure -a 2>&1"],
        capture_output=True, text=True, timeout=120,
    )
    if dpkg_fix.returncode != 0 and "locked" in dpkg_fix.stderr.lower():
        return {"status": "error", "message": f"dpkg was interrupted: {dpkg_fix.stderr.strip() or dpkg_fix.stdout.strip()}"}

    # Install the .deb package
    result = subprocess.run(
        ["dpkg", "-i", deb_path],
        capture_output=True, text=True, timeout=300,
    )

    if result.returncode != 0:
        # Try to fix dependencies
        fix_result = subprocess.run(
            ["apt-get", "install", "-f", "-y"],
            capture_output=True, text=True, timeout=300,
        )
        if fix_result.returncode != 0:
            return {
                "status": "error",
                "message": result.stderr.strip() or result.stdout.strip() or "Installation failed",
                "package_name": package_name,
            }
        # Retry dpkg after fixing dependencies
        retry_result = subprocess.run(
            ["dpkg", "-i", deb_path],
            capture_output=True, text=True, timeout=300,
        )
        if retry_result.returncode != 0:
            return {
                "status": "error",
                "message": retry_result.stderr.strip() or retry_result.stdout.strip() or "Installation failed after dependency fix",
                "package_name": package_name,
            }

    return {
        "status": "ok",
        "message": f"Package '{package_name or 'unknown'}' installed successfully",
        "package_name": package_name,
    }
