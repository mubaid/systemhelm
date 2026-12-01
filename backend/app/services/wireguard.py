import subprocess
import re
import os
import fcntl
import ipaddress
import threading
from contextlib import contextmanager
from backend.app.schemas import WGServerConfig, WGPeerInfo


WG_CONF = "/etc/wireguard/wg0.conf"
WG_CLIENT_CONF = "/etc/wireguard/wg0-client.conf"
WG_KEYS_DIR = "/etc/wireguard"
WG_SERVICE = "wg-quick@wg0"

_wg_conf_lock = threading.Lock()


@contextmanager
def _conf_exclusive():
    """Hold intra-process (_wg_conf_lock) and cross-process (fcntl LOCK_EX on
    WG_CONF) protection across one parse->write sequence.

    Production runs 2 gunicorn workers sharing the conf file; the threading
    lock alone cannot serialize them, and fcntl alone cannot serialize threads
    that must not block on IO — hence both, in a fixed order (threading lock
    first) so lock ordering is consistent everywhere.

    If the lock file itself is unusable (missing directory, read-only FS, or
    a unit test mocking `open`), fall back to the threading lock alone — the
    pre-5c behavior — rather than crashing the operation. Production (where
    /etc/wireguard is writable) always takes the fcntl path.
    """
    with _wg_conf_lock:
        f = None
        try:
            fd = os.open(WG_CONF, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                # os.fdopen (not open(fd)): wraps the fd without going through
                # builtins.open, which unit tests commonly mock.
                f = os.fdopen(fd, "r+")
            except OSError:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            fcntl.flock(f, fcntl.LOCK_EX)
        except (OSError, TypeError):
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass
            yield
            return
        try:
            yield
        finally:
            try:
                fcntl.flock(f, fcntl.LOCK_UN)
            finally:
                f.close()

BLOCKED_CIDRS = [
    ipaddress.ip_network("0.0.0.0/0"),
    ipaddress.ip_network("::/0"),
    ipaddress.ip_network("0.0.0.0/1"),
    ipaddress.ip_network("128.0.0.0/1"),
    ipaddress.ip_network("::/1"),
    ipaddress.ip_network("8000::/1"),
]


def _run_wg(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["wg"] + args, capture_output=True, text=True, timeout=10)


def _run_wg_quick(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["wg-quick"] + args, capture_output=True, text=True, timeout=30)


def _parse_wg_conf(path: str) -> dict:
    sections = {}
    current_section = None
    pending_comment = None
    with open(path) as f:
        for line in f:
            stripped = line.strip()
            if stripped.startswith('#'):
                comment = stripped[1:].strip()
                pending_comment = comment
                continue
            if stripped.startswith('[') and stripped.endswith(']'):
                section_name = stripped[1:-1]
                if section_name == 'Interface':
                    current_section = 'Interface'
                    sections['Interface'] = {}
                    pending_comment = None
                elif section_name.startswith('Peer'):
                    current_section = section_name
                    sections[section_name] = {}
                    if pending_comment:
                        sections[section_name]['_name'] = pending_comment
                        pending_comment = None
                continue
            pending_comment = None
            if '=' in stripped and current_section:
                key, _, val = stripped.partition('=')
                key = key.strip()
                val = val.strip()
                sections[current_section][key] = val
    return sections


def _write_conf(path: str, sections: dict):
    lines = []
    for section_name, section_data in sections.items():
        if section_name.startswith('Peer') and section_data.get('_name'):
            lines.append(f"# {section_data['_name']}")
        lines.append(f"[{section_name}]")
        for key, val in section_data.items():
            if key.startswith('_'):
                continue
            lines.append(f"{key} = {val}")
        lines.append("")
    content = "\n".join(lines).strip() + "\n"
    with open(path, "w") as f:
        f.write(content)
    os.chmod(path, 0o600)


def _get_next_ip(sections: dict) -> str:
    peers = [s for s in sections if s.startswith("Peer")]
    used_ips = set()
    for section in peers:
        if "AllowedIPs" in sections[section]:
            ip = sections[section]["AllowedIPs"].strip().split("/")[0]
            used_ips.add(ip)
    base = "10.9.0"
    for i in range(2, 255):
        candidate = f"{base}.{i}"
        if candidate not in used_ips:
            return candidate
    return ""



def _empty_server_config() -> WGServerConfig:
    """Same-shape empty config used when WG_CONF is missing — the /status
    route must not 500 on a machine without WireGuard configured."""
    return WGServerConfig(
        address="",
        listen_port=51820,
        public_key="",
        peers=[],
    )


def get_server_config() -> WGServerConfig:
    if not os.path.exists(WG_CONF):
        return _empty_server_config()
    sections = _parse_wg_conf(WG_CONF)
    interface = sections.get("Interface", {})
    public_key = subprocess.run(
        ["wg", "show", "wg0", "public-key"],
        capture_output=True, text=True, timeout=5
    ).stdout.strip()
    try:
        listen_port = int(interface.get("ListenPort", "51820"))
    except (TypeError, ValueError):
        listen_port = 51820
    peers = []
    for section_name, section_data in sections.items():
        if section_name.startswith("Peer"):
            peer_data = {
                "name": section_data.get("_name", ""),
                "public_key": section_data.get("PublicKey", ""),
                "allowed_ips": section_data.get("AllowedIPs", ""),
                "enabled": True,
            }
            peers.append(peer_data)
    return WGServerConfig(
        address=interface.get("Address", ""),
        listen_port=listen_port,
        public_key=public_key,
        post_up=interface.get("PostUp", ""),
        post_down=interface.get("PostDown", ""),
        peers=peers,
    )


def get_peers() -> list[WGPeerInfo]:
    if not os.path.exists(WG_CONF):
        return []
    sections = _parse_wg_conf(WG_CONF)
    peers = []
    for section_name, section_data in sections.items():
        if not section_name.startswith("Peer"):
            continue
        pubkey = section_data.get("PublicKey", "")
        allowed = section_data.get("AllowedIPs", "")
        peer_info = WGPeerInfo(
            public_key=pubkey,
            allowed_ips=allowed,
            name=section_data.get("_name", ""),
            enabled=True,
        )
        peers.append(peer_info)
    return peers


def get_peer_runtime_info() -> list[dict]:
    result = _run_wg(["show", "wg0", "peers"])
    if result.returncode != 0:
        return []
    pubkeys = [p.strip() for p in result.stdout.strip().splitlines() if p.strip()]
    hs_result = _run_wg(["show", "wg0", "latest-handshakes"])
    ep_result = _run_wg(["show", "wg0", "endpoints"])
    tx_result = _run_wg(["show", "wg0", "transfer"])
    ka_result = _run_wg(["show", "wg0", "persistent-keepalive"])
    import time
    now = int(time.time())
    hs_map = {}
    for line in hs_result.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].isdigit():
            hs_map[parts[0]] = int(parts[1])
    ep_map = {}
    for line in ep_result.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            ep_map[parts[0]] = parts[1]
    tx_map = {}
    for line in tx_result.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            tx_map[parts[0]] = (int(parts[1]) if parts[1].isdigit() else 0, int(parts[2]) if parts[2].isdigit() else 0)
    ka_map = {}
    for line in ka_result.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            ka_map[parts[0]] = parts[1]
    info = []
    for pubkey in pubkeys:
        hs_ts = hs_map.get(pubkey, 0)
        rx, tx = tx_map.get(pubkey, (0, 0))
        info.append({
            "public_key": pubkey,
            "endpoint": ep_map.get(pubkey, ""),
            "latest_handshake": str(hs_ts),
            "transfer_rx": rx,
            "transfer_tx": tx,
            "persistent_keepalive": ka_map.get(pubkey, "0"),
            "connected": (now - hs_ts) < 120 if hs_ts > 0 else False,
        })
    return info


def generate_keypair() -> tuple[str, str]:
    private = subprocess.run(["wg", "genkey"], capture_output=True, text=True, timeout=5).stdout.strip()
    public = subprocess.run(
        ["wg", "pubkey"], input=private, capture_output=True, text=True, timeout=5
    ).stdout.strip()
    return private, public


def _validate_allowed_ips(allowed_ips: str) -> str | None:
    entries = [e.strip() for e in allowed_ips.split(",") if e.strip()]
    parsed = []
    for cidr in entries:
        try:
            net = ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            return f"Invalid CIDR in AllowedIPs: {cidr}"
        for blocked in BLOCKED_CIDRS:
            if net == blocked:
                return f"AllowedIPs '{blocked}' is rejected — use scoped subnets (e.g. 10.9.0.0/24) to prevent lateral movement"
        parsed.append(net)

    ipv4_nets = [n for n in parsed if isinstance(n, ipaddress.IPv4Network)]
    ipv6_nets = [n for n in parsed if isinstance(n, ipaddress.IPv6Network)]

    def _covers_all(nets, family):
        if family == 4:
            full = ipaddress.ip_network("0.0.0.0/0")
        else:
            full = ipaddress.ip_network("::/0")
        collapsed = list(ipaddress.collapse_addresses(nets))
        return len(collapsed) == 1 and collapsed[0] == full

    if _covers_all(ipv4_nets, 4):
        return "AllowedIPs collectively cover full IPv4 internet (0.0.0.0/0) — not permitted"
    if _covers_all(ipv6_nets, 6):
        return "AllowedIPs collectively cover full IPv6 internet (::/0) — not permitted"

    return None


def _detect_lan_subnets() -> list[str]:
    try:
        result = subprocess.run(
            ["ip", "-4", "route"], capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return []
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []
    subnets = []
    for line in result.stdout.strip().splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        dst = parts[0]
        dev = ""
        if "dev" in parts:
            dev = parts[parts.index("dev") + 1]
        if dev in ("lo", "wg0") or dst == "default" or dst.startswith("169.254"):
            continue
        if dev.startswith("br-") or "docker" in dev:
            continue
        if "/" in dst and not dst.endswith("/32"):
            subnets.append(dst)
    return subnets


def _check_ip_forwarding() -> dict:
    issues = []
    try:
        result = subprocess.run(
            ["sysctl", "-n", "net.ipv4.ip_forward"],
            capture_output=True, text=True, timeout=5
        )
        if result.stdout.strip() != "1":
            issues.append("net.ipv4.ip_forward is disabled")
    except (subprocess.TimeoutExpired, FileNotFoundError):
        issues.append("sysctl not available to check net.ipv4.ip_forward")
    return {"ok": len(issues) == 0, "issues": issues}


_ENDPOINT_RE = re.compile(
    r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?)*"
    r"|(?:\d{1,3}\.){3}\d{1,3}"
    r"|\[[0-9a-fA-F:]+\])"
    r"(?::(\d{1,5}))?$"
)


def _validate_endpoint_value(endpoint: str) -> str | None:
    if not endpoint:
        return None
    if len(endpoint) > 256:
        return "Endpoint too long (max 256 characters)"
    if "\n" in endpoint or "\r" in endpoint or "\t" in endpoint:
        return "Endpoint must not contain whitespace"
    m = _ENDPOINT_RE.match(endpoint)
    if not m:
        return "Endpoint must be hostname[:port], IPv4[:port], or [IPv6][:port]"
    port_str = m.group(1)
    if port_str:
        port = int(port_str)
        if port < 1 or port > 65535:
            return f"Invalid port number: {port}"
    return None


def add_peer(
    name: str,
    allowed_ips: str,
    endpoint: str = "",
    persistent_keepalive: int = 0,
    generate_keys: bool = True,
    private_key: str = "",
    public_key: str = "",
    dns: str = "",
    client_endpoint: str = "",
) -> dict:
    if generate_keys:
        private_key, public_key = generate_keypair()
        safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', name) if name else re.sub(r'[^a-zA-Z0-9_-]', '_', public_key[:8])
        key_path = os.path.join(WG_KEYS_DIR, f"{safe_name}_private.key")
        with open(key_path, "w") as f:
            f.write(private_key)
        os.chmod(key_path, 0o600)
    elif not public_key or not private_key:
        return {"status": "error", "message": "Both private_key and public_key required when not generating"}
    if allowed_ips:
        validation_error = _validate_allowed_ips(allowed_ips)
        if validation_error:
            return {"status": "error", "message": validation_error}
    for ep_name, ep_val in [("endpoint", endpoint), ("client_endpoint", client_endpoint)]:
        ep_error = _validate_endpoint_value(ep_val)
        if ep_error:
            return {"status": "error", "message": f"Invalid {ep_name}: {ep_error}"}
    auto_ip = not allowed_ips
    fwd_check = _check_ip_forwarding()
    if not fwd_check["ok"]:
        return {"status": "error", "message": f"IP forwarding is disabled ({', '.join(fwd_check['issues'])}). Enable net.ipv4.ip_forward before adding routing-scoped peers."}

    with _conf_exclusive():
        sections = _parse_wg_conf(WG_CONF)
        if auto_ip:
            # Allocated under the lock: a concurrent add cannot hand out the
            # same address between check and write.
            fresh = _get_next_ip(sections)
            if not fresh:
                return {"status": "error", "message": "No available IP addresses"}
            allowed_ips = fresh + "/32"
        peer_sections = [s for s in sections if s.startswith("Peer")]
        next_num = len(peer_sections) + 1
        section = f"Peer {next_num}"
        sections[section] = {"PublicKey": public_key, "AllowedIPs": allowed_ips}
        if name:
            sections[section]["_name"] = name
        _write_conf(WG_CONF, sections)

    result = _run_wg(["set", "wg0", "peer", public_key, "allowed-ips", allowed_ips])
    if result.returncode != 0:
        if "No such device" in result.stderr or "does not exist" in result.stderr:
            result = _run_wg_quick(["up", "wg0"])
            if result.returncode != 0:
                return {"status": "error", "message": result.stderr.strip()}
        else:
            return {"status": "error", "message": result.stderr.strip()}
    server_public_key = subprocess.run(["wg", "show", "wg0", "public-key"], capture_output=True, text=True, timeout=5).stdout.strip()
    wg_interface = sections.get("Interface", {})
    server_address = wg_interface.get("Address", "")
    server_subnet = server_address.rsplit(".", 1)[0] + ".0/24" if "/" in server_address else "10.9.0.0/24"
    lan_subnets = _detect_lan_subnets()
    routed_parts = [server_subnet] + [s for s in lan_subnets if s != server_subnet]
    routed_ips = ",".join(routed_parts)
    client_config = generate_client_config(
        private_key=private_key,
        address=allowed_ips,
        server_public_key=server_public_key,
        endpoint=endpoint or client_endpoint,
        dns=dns or "10.9.0.1",
        persistent_keepalive=persistent_keepalive,
        peer_name=name,
        allowed_ips=routed_ips,
    )
    return {
        "status": "ok",
        "message": f"Peer '{name or public_key[:8]}' added",
        "private_key": private_key,
        "public_key": public_key,
        "allowed_ips": allowed_ips,
        "client_config": client_config,
    }


def remove_peer(public_key: str) -> dict:
    result = _run_wg(["set", "wg0", "peer", public_key, "remove"])
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip()}

    with _conf_exclusive():
        sections = _parse_wg_conf(WG_CONF)
        to_remove = None
        for section_name, section_data in sections.items():
            if section_name.startswith("Peer") and section_data.get("PublicKey") == public_key:
                to_remove = section_name
                break
        if to_remove:
            del sections[to_remove]
            _write_conf(WG_CONF, sections)

    return {"status": "ok", "message": "Peer removed"}


def toggle_peer(public_key: str, enabled: bool) -> dict:
    with _conf_exclusive():
        sections = _parse_wg_conf(WG_CONF)
        target = None
        for section_name, section_data in sections.items():
            if section_name.startswith("Peer") and section_data.get("PublicKey") == public_key:
                target = section_name
                break
        if not target:
            return {"status": "error", "message": "Peer not found"}
        if not enabled:
            del sections[target]
        _write_conf(WG_CONF, sections)

    result = _run_wg_quick(["up", "wg0"])
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip()}
    return {"status": "ok", "message": f"Peer {'disabled' if not enabled else 'enabled'}"}


def generate_client_config(
    private_key: str,
    address: str,
    server_public_key: str,
    endpoint: str,
    dns: str = "10.9.0.1",
    persistent_keepalive: int = 0,
    peer_name: str = "",
    allowed_ips: str = "",
) -> str:
    routed_ips = allowed_ips or address.rsplit(".", 1)[0] + ".0/24"
    config = f"""[Interface]
Address = {address}
PrivateKey = {private_key}
DNS = {dns}

[Peer]
PublicKey = {server_public_key}
AllowedIPs = {routed_ips}
Endpoint = {endpoint}"""
    if persistent_keepalive > 0:
        config += f"\nPersistentKeepalive = {persistent_keepalive}"
    return config


def generate_qr_code(config: str) -> bytes:
    import subprocess as sp
    result = sp.run(
        ["qrencode", "-t", "PNG", "-o", "-", "-s", "8"],
        input=config.encode(), capture_output=True, timeout=10
    )
    if result.returncode == 0:
        return result.stdout
    lines = config.split("\n")
    qr_lines = []
    for line in lines:
        if len(line) > 70:
            qr_lines.append(line[:70])
        else:
            qr_lines.append(line)
    qr_text = "\n".join(qr_lines)
    result = sp.run(
        ["qrencode", "-t", "UTF8", "-s", "3"],
        input=qr_text, capture_output=True, text=True, timeout=10
    )
    if result.returncode == 0:
        return result.stdout.encode()
    return config.encode()


def get_interface_address() -> str:
    result = subprocess.run(
        ["ip", "-4", "addr", "show", "wg0"],
        capture_output=True, text=True, timeout=5
    )
    if result.returncode == 0:
        match = re.search(r"inet\s+(\S+)", result.stdout)
        if match:
            return match.group(1)
    return ""


def get_listen_port() -> int:
    result = _run_wg(["show", "wg0", "listen-port"])
    if result.returncode == 0:
        try:
            return int(result.stdout.strip())
        except ValueError:
            pass
    return 51820


def get_dns_from_client_config() -> str:
    if os.path.exists(WG_CLIENT_CONF):
        sections = _parse_wg_conf(WG_CLIENT_CONF)
        if "Interface" in sections:
            return sections["Interface"].get("DNS", "10.9.0.1")
    return "10.9.0.1"


def get_endpoint() -> str:
    if os.path.exists(WG_CLIENT_CONF):
        sections = _parse_wg_conf(WG_CLIENT_CONF)
        if "Peer" in sections:
            return sections["Peer"].get("Endpoint", "")
    return ""


def control_service(action: str) -> dict:
    if action == "start":
        fwd_check = _check_ip_forwarding()
        if not fwd_check["ok"]:
            return {"status": "error", "message": f"IP forwarding disabled ({', '.join(fwd_check['issues'])}). Enable net.ipv4.ip_forward before starting WireGuard."}
        result = _run_wg_quick(["up", "wg0"])
    elif action == "stop":
        result = _run_wg_quick(["down", "wg0"])
    elif action == "restart":
        fwd_check = _check_ip_forwarding()
        if not fwd_check["ok"]:
            return {"status": "error", "message": f"IP forwarding disabled ({', '.join(fwd_check['issues'])}). Enable net.ipv4.ip_forward before starting WireGuard."}
        _run_wg_quick(["down", "wg0"])
        result = _run_wg_quick(["up", "wg0"])
    else:
        return {"status": "error", "message": f"Unknown action: {action}"}
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip()}
    return {"status": "ok", "message": f"WireGuard {action}ed"}
