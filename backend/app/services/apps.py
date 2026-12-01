import subprocess
import re
from backend.app.schemas import AppInfo

_SYSTEM_LIBS = re.compile(
    r"^(lib[a-z0-9]|python[23][.-]|perl-|ruby-|node-|java[0-9]|"
    r".*-dev$|.*-data$|.*-doc$|.*-common$|.*-bin$|.*-lib$|"
    r"linux-[a-z0-9]|gcc-|g\+\+-|cpp-|.*-headers|"
    r"initramfs|udev|systemd-|dbus-|libreoffice-common|"
    r"tzdata|ca-certificates|openssl|sudo)$"
)

_KNOWN_APPS = re.compile(
    r"^(nginx|apache2|mariadb|mysql|postgresql|redis|mongodb|nodejs|npm|"
    r"docker|git|vim|nano|htop|curl|wget|openssh|fail2ban|"
    r"nextcloud|pi-hole|home-assistant|mosquitto|grafana|"
    r"prometheus|telegraf|influxdb|elasticsearch|kibana|"
    r"jenkins|sonarr|radarr|plex|jellyfin|transmission|"
    r"transmission-daemon|qbittorrent|deluge|sabnzbd|"
    r"pihole|unbound|wireguard|openvpn|tor|"
    r"ffmpeg|imagemagick|ghostscript|cups|"
    r"samba|nfs-kernel-server|vsftpd|proftpd|"
    r"bind9|dnsmasq|avahi-daemon|"
    r"certbot|letsencrypt|"
    r"php[0-9.-]*|composer|"
    r"openjdk|openjre|"
    r"golang|rustc|cargo|python3-venv|pipx|"
    r"tmux|screen|zsh|fish|bash-completion|"
    r"rsync|unzip|zip|p7zip|tar|gzip|"
    r"build-essential|cmake|meson|pkg-config|"
    r"ufw|iptables|net-tools|iproute2|"
    r"docker-ce|docker-compose|portainer|"
    r"wg-quick|wireguard-tools)$"
)


def _is_app_package(name: str, description: str) -> bool:
    if _KNOWN_APPS.match(name):
        return True
    if _SYSTEM_LIBS.match(name):
        return False
    if len(name) < 4 and not _KNOWN_APPS.match(name):
        return False
    desc_lower = description.lower() if description else ""
    if any(kw in desc_lower for kw in [
        "shared library", "static library", "development files",
        "header files", "documentation", "data files", "plugin for",
        "module for python", "python module", "python library",
    ]):
        return False
    return True


def list_apps() -> list[AppInfo]:
    manual_result = subprocess.run(
        ["apt-mark", "showmanual"],
        capture_output=True, text=True, timeout=30,
    )
    if manual_result.returncode != 0:
        return []

    manual_pkgs = set(
        line.strip() for line in manual_result.stdout.strip().split("\n")
        if line.strip()
    )

    query_result = subprocess.run(
        ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Installed-Size}\t${Description}\n"],
        capture_output=True, text=True, timeout=30,
    )
    if query_result.returncode != 0:
        return []

    apps = []
    for line in query_result.stdout.strip().split("\n"):
        if not line:
            continue
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue

        name, version, size_kb, description = parts
        if name not in manual_pkgs:
            continue
        if not _is_app_package(name, description):
            continue

        size_bytes = int(size_kb) * 1024 if size_kb.isdigit() else 0
        desc_short = description.split(". ")[0].strip()[:150]

        apps.append(AppInfo(
            name=name,
            version=version,
            description=desc_short,
            size_bytes=size_bytes,
            source="manual",
        ))

    apps.sort(key=lambda a: a.name.lower())
    return apps


def uninstall_app(name: str) -> dict:
    if not re.match(r"^[a-z0-9][a-z0-9.+\-]*$", name) or len(name) > 256:
        return {"status": "error", "message": f"Invalid package name: {name}"}

    check = subprocess.run(
        ["dpkg-query", "-W", "-f=${Status}", name],
        capture_output=True, text=True, timeout=10,
    )
    if check.returncode != 0 or "not-installed" in check.stdout:
        return {"status": "error", "message": f"Package '{name}' is not installed"}

    proc = subprocess.Popen(
        ["apt-get", "purge", "-y", name],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        stdout, _ = proc.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        proc.kill()
        return {"status": "error", "message": "Uninstall timed out after 10 minutes"}

    if proc.returncode != 0:
        error_msg = stdout.strip()[-500:] if stdout else "Unknown error"
        return {"status": "error", "message": f"Failed to uninstall: {error_msg}"}

    try:
        subprocess.run(
            ["apt-get", "autoremove", "-y"],
            capture_output=True, text=True, timeout=120,
        )
    except (subprocess.TimeoutExpired, OSError):
        pass

    return {"status": "ok", "message": f"Package '{name}' uninstalled successfully"}
