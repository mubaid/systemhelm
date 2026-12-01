import json
import shlex
import subprocess
import re
from pathlib import Path

CATALOG_PATH = Path(__file__).parent.parent / "data" / "app_catalog.json"


def _load_catalog() -> list[dict]:
    try:
        with open(CATALOG_PATH, "r") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return []


def _get_installed_packages() -> set[str]:
    result = subprocess.run(
        ["dpkg-query", "-W", "-f=${Package}\t${Status}\n"],
        capture_output=True, text=True, timeout=30,
    )
    installed = set()
    if result.returncode == 0:
        for line in result.stdout.strip().split("\n"):
            parts = line.split("\t")
            if len(parts) == 2 and "installed" in parts[1]:
                installed.add(parts[0])
    return installed


def list_catalog() -> list[dict]:
    catalog = _load_catalog()
    installed_pkgs = _get_installed_packages()

    result = []
    for app in catalog:
        pkgs = app.get("packages", [])
        primary = pkgs[0] if pkgs else ""
        is_installed = primary in installed_pkgs or any(p in installed_pkgs for p in pkgs)
        result.append({
            "id": app["id"],
            "name": app["name"],
            "category": app["category"],
            "description": app["description"],
            "packages": pkgs,
            "icon": app.get("icon", "Package"),
            "installed": is_installed,
        })

    return result


def install_app(app_id: str) -> dict:
    catalog = _load_catalog()
    app = next((a for a in catalog if a["id"] == app_id), None)
    if not app:
        return {"status": "error", "message": f"App '{app_id}' not found in catalog"}

    packages = app.get("packages", [])
    if not packages:
        return {"status": "error", "message": f"No packages defined for '{app_id}'"}

    for pkg in packages:
        if not re.match(r"^[a-z0-9][a-z0-9.+\-]*$", pkg) or len(pkg) > 256:
            return {"status": "error", "message": f"Invalid package name: {pkg}"}

    proc = subprocess.Popen(
        ["bash", "-c", f"DEBIAN_FRONTEND=noninteractive {' '.join(['apt-get', 'install', '-y'] + [shlex.quote(p) for p in packages])} 2>&1"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        stdout, _ = proc.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        proc.kill()
        return {"status": "error", "message": "Installation timed out after 10 minutes"}

    if proc.returncode != 0:
        error_msg = stdout.strip()[-500:] if stdout else "Unknown error"
        return {"status": "error", "message": f"Failed to install: {error_msg}"}

    post_install = app.get("post_install")
    post_output = ""
    if post_install:
        try:
            post_result = subprocess.run(
                ["bash", "-c", post_install],
                capture_output=True, text=True, timeout=120,
            )
            post_output = post_result.stdout.strip() or post_result.stderr.strip()
        except (subprocess.TimeoutExpired, OSError) as e:
            post_output = f"Post-install step failed: {str(e)}"

    return {
        "status": "ok",
        "message": f"'{app['name']}' installed successfully",
        "post_output": post_output[:500] if post_output else None,
    }
