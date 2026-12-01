import subprocess
import ipaddress
from backend.app.schemas import UFWStatus, UFWRule


def _validate_from(from_: str) -> str | None:
    if not from_ or from_.lower() in ("any", ""):
        return None
    try:
        if "/" in from_:
            ipaddress.ip_network(from_, strict=False)
        else:
            ipaddress.ip_address(from_)
    except ValueError:
        return f"Invalid IP or CIDR: {from_}"
    return None


def _validate_port(port: str) -> str | None:
    if not port:
        return "Port is required"
    port = port.strip()
    if ":" in port:
        parts = port.split(":")
        if len(parts) != 2:
            return f"Invalid port range: {port}"
        for p in parts:
            err = _validate_port(p)
            if err:
                return err
        if int(parts[0]) >= int(parts[1]):
            return f"Invalid port range: {port}"
        return None
    try:
        p = int(port)
        if p < 1 or p > 65535:
            return f"Port out of range: {p}"
    except ValueError:
        return f"Invalid port: {port}"
    return None


def _validate_protocol(protocol: str) -> str | None:
    if protocol.lower() not in ("any", "tcp", "udp", ""):
        return f"Invalid protocol: {protocol} (must be tcp, udp, or any)"
    return None


def get_ufw_status() -> UFWStatus:
    result = subprocess.run(["ufw", "status", "verbose"], capture_output=True, text=True, timeout=10)
    if result.returncode != 0 or "inactive" in result.stdout.lower():
        return UFWStatus(enabled=False, logging="off", default_incoming="", default_outgoing="", default_routed="")

    lines = result.stdout.strip().splitlines()
    defaults = {"incoming": "", "outgoing": "", "routed": ""}
    logging_val = "off"

    for line in lines:
        if line.startswith("Default:"):
            parts = line.split("(", 1)
            if len(parts) == 2:
                rule_parts = parts[1].rstrip(")").split(";")
                for rp in rule_parts:
                    rp = rp.strip()
                    if rp.startswith("deny") or rp.startswith("allow") or rp.startswith("reject"):
                        if "incoming" in rp:
                            defaults["incoming"] = rp.split()[0]
                        elif "outgoing" in rp:
                            defaults["outgoing"] = rp.split()[0]
                        elif "routed" in rp:
                            defaults["routed"] = rp.split()[0]
        if line.startswith("Logging:"):
            logging_val = line.split(":", 1)[1].strip().lower()

    return UFWStatus(
        enabled=True,
        logging=logging_val,
        default_incoming=defaults["incoming"],
        default_outgoing=defaults["outgoing"],
        default_routed=defaults["routed"],
    )


def get_ufw_rules() -> list[UFWRule]:
    result = subprocess.run(["ufw", "status", "numbered"], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return []

    rules = []
    for line in result.stdout.strip().splitlines():
        match = _parse_ufw_numbered_line(line)
        if match:
            rules.append(match)
    return rules


def _parse_ufw_numbered_line(line: str) -> UFWRule | None:
    match = __import__("re").match(r"^\[(\d+)\]\s+(.+)", line)
    if not match:
        return None
    num = int(match.group(1))
    rest = match.group(2)

    parts = rest.split()
    if len(parts) < 3:
        return None

    to = parts[0]
    action = parts[1]
    from_ = parts[2] if len(parts) > 2 else "ANYWHERE"
    port = ""
    protocol = ""

    for i, p in enumerate(parts[3:], 3):
        if p == "dpt:" and i + 1 < len(parts):
            port = parts[i + 1]
        if p == "proto" and i + 1 < len(parts):
            protocol = parts[i + 1]

    return UFWRule(to=to, action=action, from_=from_, port=port, protocol=protocol, number=num)


def enable_ufw() -> dict:
    result = subprocess.run(["ufw", "--force", "enable"], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Failed to enable UFW"}
    return {"status": "ok", "message": "Firewall enabled"}


def disable_ufw() -> dict:
    result = subprocess.run(["ufw", "--force", "disable"], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Failed to disable UFW"}
    return {"status": "ok", "message": "Firewall disabled"}


SENSITIVE_PORTS = {"22", "5252", "2375", "2376"}
SENSITIVE_PORT_NAMES = {"22": "SSH", "5252": "SystemHelm", "2375": "Docker (unencrypted)", "2376": "Docker TLS"}


def _expand_ports(port: str):
    """Lazily yield every port in *port* (single port or ``start:end`` range).

    A generator (not a list): callers scanning for sensitive ports refuse on
    the first hit without materializing ranges like ``22:65535``.
    """
    port = port.strip()
    if ":" in port:
        start, end = port.split(":")
        for p in range(int(start), int(end) + 1):
            yield str(p)
        return
    yield port


def add_ufw_rule(port: str, protocol: str = "any", action: str = "allow", from_: str = "any") -> dict:
    cmd = ["ufw", "--force"]
    if action not in ("allow", "deny", "reject", "limit"):
        return {"status": "error", "message": f"Invalid action: {action}"}
    port_err = _validate_port(port)
    if port_err:
        return {"status": "error", "message": port_err}
    proto_err = _validate_protocol(protocol)
    if proto_err:
        return {"status": "error", "message": proto_err}
    from_err = _validate_from(from_)
    if from_err:
        return {"status": "error", "message": from_err}
    if action in ("allow", "limit") and from_.lower() in ("any", ""):
        for candidate in _expand_ports(port):
            if candidate in SENSITIVE_PORTS:
                port_name = SENSITIVE_PORT_NAMES.get(candidate, candidate)
                return {"status": "error", "message": f"Refused: opening {port_name} (port {candidate}) to any source is a security risk. Specify an allowed source IP or CIDR."}
    cmd.append(action)
    if from_ and from_.lower() != "any":
        cmd.extend(["from", from_])
    cmd.extend(["to", "any", "port", port])
    if protocol.lower() not in ("any", ""):
        cmd.extend(["proto", protocol])

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Failed to add rule"}
    return {"status": "ok", "message": f"Rule added: {action} {port}/{protocol}"}


def delete_ufw_rule(rule_number: int) -> dict:
    result = subprocess.run(
        ["ufw", "--force", "delete", str(rule_number)],
        capture_output=True, text=True, timeout=10
    )
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Failed to delete rule"}
    return {"status": "ok", "message": f"Rule {rule_number} deleted"}


def reset_ufw() -> dict:
    result = subprocess.run(["ufw", "--force", "reset"], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return {"status": "error", "message": result.stderr.strip() or "Failed to reset UFW"}
    return {"status": "ok", "message": "Firewall reset"}
