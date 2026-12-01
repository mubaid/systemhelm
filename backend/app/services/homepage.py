import subprocess
import socket


KNOWN_SERVICES = {
    22:    {"name": "SSH", "icon": "Terminal", "color": "#64748b"},
    53:    {"name": "DNS", "icon": "Globe", "color": "#3b82f6"},
    80:    {"name": "HTTP", "icon": "Globe", "color": "#10b981"},
    443:   {"name": "HTTPS", "icon": "Lock", "color": "#10b981"},
    3000:  {"name": "AdGuard Home", "icon": "Shield", "color": "#10b981"},
    3001:  {"name": "Grafana", "icon": "BarChart3", "color": "#f59e0b"},
    32400: {"name": "Plex", "icon": "Film", "color": "#f59e0b"},
    5055:  {"name": "Radarr", "icon": "Video", "color": "#3b82f6"},
    7878:  {"name": "Sonarr", "icon": "Tv", "color": "#3b82f6"},
    8686:  {"name": "Lidarr", "icon": "Music", "color": "#8b5cf6"},
    8989:  {"name": "Prowlarr", "icon": "Search", "color": "#f59e0b"},
    9117:  {"name": "Jackett", "icon": "Satellite", "color": "#3b82f6"},
    6767:  {"name": "NZBGet", "icon": "Download", "color": "#10b981"},
    6789:  {"name": "NZBGet", "icon": "Download", "color": "#10b981"},
    8080:  {"name": "HTTP Proxy", "icon": "Globe", "color": "#64748b"},
    8081:  {"name": "HTTP Alt", "icon": "Globe", "color": "#64748b"},
    8112:  {"name": "Deluge", "icon": "Download", "color": "#10b981"},
    8118:  {"name": "Privoxy", "icon": "Shield", "color": "#64748b"},
    8384:  {"name": "Syncthing", "icon": "RefreshCw", "color": "#3b82f6"},
    8388:  {"name": "Shadowsocks", "icon": "Shield", "color": "#8b5cf6"},
    8888:  {"name": "OctoPrint", "icon": "Printer", "color": "#ef4444"},
    9090:  {"name": "Prometheus", "icon": "Activity", "color": "#ef4444"},
    9091:  {"name": "qBittorrent", "icon": "Download", "color": "#3b82f6"},
    9093:  {"name": "Transmission", "icon": "Download", "color": "#10b981"},
    10000: {"name": "Webmin", "icon": "Settings", "color": "#7c3aed"},
    1880:  {"name": "Node-RED", "icon": "Cpu", "color": "#ef4444"},
    1883:  {"name": "MQTT", "icon": "Wifi", "color": "#ef4444"},
    2375:  {"name": "Docker API", "icon": "Container", "color": "#3b82f6"},
    2376:  {"name": "Docker TLS", "icon": "Container", "color": "#3b82f6"},
    4200:  {"name": "Portainer", "icon": "Container", "color": "#3b82f6"},
    5252:  {"name": "SystemHelm", "icon": "LayoutDashboard", "color": "#3b82f6"},
    6443:  {"name": "Kubernetes", "icon": "Cloud", "color": "#3b82f6"},
    6881:  {"name": "BitTorrent", "icon": "Download", "color": "#64748b"},
    8123:  {"name": "Home Assistant", "icon": "Home", "color": "#3b82f6"},
    8443:  {"name": "HTTPS Alt", "icon": "Lock", "color": "#10b981"},
    8553:  {"name": "AdGuard DNS", "icon": "Shield", "color": "#10b981"},
    9443:  {"name": "UniFi", "icon": "Wifi", "color": "#3b82f6"},
    27017: {"name": "MongoDB", "icon": "Database", "color": "#10b981"},
    3306:  {"name": "MySQL", "icon": "Database", "color": "#f59e0b"},
    5432:  {"name": "PostgreSQL", "icon": "Database", "color": "#3b82f6"},
    6379:  {"name": "Redis", "icon": "Database", "color": "#ef4444"},
    25:    {"name": "SMTP", "icon": "Mail", "color": "#64748b"},
    110:   {"name": "POP3", "icon": "Mail", "color": "#64748b"},
    143:   {"name": "IMAP", "icon": "Mail", "color": "#64748b"},
    587:   {"name": "SMTP TLS", "icon": "Mail", "color": "#64748b"},
    993:   {"name": "IMAPS", "icon": "Mail", "color": "#64748b"},
    995:   {"name": "POP3S", "icon": "Mail", "color": "#64748b"},
    21:    {"name": "FTP", "icon": "FolderOpen", "color": "#64748b"},
    2049:  {"name": "NFS", "icon": "HardDrive", "color": "#64748b"},
    445:   {"name": "SMB", "icon": "FolderOpen", "color": "#3b82f6"},
    139:   {"name": "NetBIOS", "icon": "FolderOpen", "color": "#64748b"},
    1194:  {"name": "OpenVPN", "icon": "Lock", "color": "#3b82f6"},
    51820: {"name": "WireGuard", "icon": "GlobeLock", "color": "#10b981"},
    1337:  {"name": "Game Server", "icon": "Gamepad2", "color": "#8b5cf6"},
    25565: {"name": "Minecraft", "icon": "Gamepad2", "color": "#10b981"},
    27015: {"name": "Steam", "icon": "Gamepad2", "color": "#64748b"},
}


def _get_listening_ports() -> list[dict]:
    result = subprocess.run(
        ["ss", "-tlnp"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode != 0:
        return []

    ports = []
    for line in result.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue

        local_addr = parts[3]
        port_str = local_addr.rsplit(":", 1)[-1]
        try:
            port = int(port_str)
        except ValueError:
            continue

        if port == 0:
            continue

        host = "127.0.0.1"
        if local_addr.startswith("[::]:"):
            host = "::"
        elif local_addr.startswith("0.0.0.0:"):
            host = "0.0.0.0"
        elif local_addr.startswith("*:"):
            host = "0.0.0.0"
        elif local_addr.startswith("127.0.0.1:") or local_addr.startswith("::1:"):
            host = "127.0.0.1"
        else:
            host = "0.0.0.0"

        process = ""
        if len(parts) > 5:
            proc_info = parts[5]
            if 'users:' in proc_info:
                name_part = proc_info.split('users:')[1]
                for chunk in name_part.split('"):'):
                    if "(" in chunk:
                        process = chunk.strip('()"')
                        break

        is_loopback = local_addr.startswith("127.") or local_addr.startswith("::1") or local_addr.startswith("[::1]")

        ports.append({
            "port": port,
            "host": host,
            "process": process,
            "is_loopback": is_loopback,
        })

    return ports


def _try_connect(host: str, port: int) -> bool:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1)
        result = sock.connect_ex(("127.0.0.1" if host in ("0.0.0.0", "::") else host, port))
        sock.close()
        return result == 0
    except OSError:
        return False


def _build_url(host: str, port: int, service_info: dict | None, public_host: str | None = None) -> str:
    scheme = "https" if port in {443, 8443, 9443} else "http"
    if host in ("0.0.0.0", "::"):
        target = public_host or "127.0.0.1"
    else:
        target = host
    if ":" in target and not target.startswith("["):
        # Bare IPv6 literal (e.g. "::1" from _parse_public_host): brackets
        # are required in the authority component of a URL.
        target = f"[{target}]"
    return f"{scheme}://{target}:{port}"


def discover_services(public_host: str | None = None) -> list[dict]:
    ports = _get_listening_ports()
    services = []
    seen = set()

    for p in ports:
        port = p["port"]
        if port in seen:
            continue
        seen.add(port)

        service_info = KNOWN_SERVICES.get(port)

        reachable = _try_connect(p["host"], port)
        if not reachable:
            continue

        url = _build_url(p["host"], port, service_info, public_host=public_host)

        if service_info:
            services.append({
                "port": port,
                "name": service_info["name"],
                "icon": service_info["icon"],
                "color": service_info["color"],
                "url": url,
                "process": p["process"],
                "is_loopback": p["is_loopback"],
                "is_known": True,
            })
        else:
            services.append({
                "port": port,
                "name": f"Service (port {port})",
                "icon": "Server",
                "color": "#64748b",
                "url": url,
                "process": p["process"],
                "is_loopback": p["is_loopback"],
                "is_known": False,
            })

    return services
