import ipaddress
import re
from fastapi import APIRouter, Depends, Request
from backend.app.schemas import DiscoveredService
from backend.app.services.homepage import discover_services
from backend.app.dependencies import get_current_user

router = APIRouter(prefix="/api/homepage", tags=["homepage"])

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)"
    r"(\.[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$"
)


def _parse_public_host(host_header: str) -> str | None:
    """Extract a bare hostname/IP from a Host header value.

    Accepts ``hostname``, ``hostname:port``, ``ipv4``, ``ipv4:port`` and
    bracketed IPv6 (``[::1]``, ``[::1]:port``). Rejects empty values,
    paths, query strings and userinfo/credentials — such input yields None
    (no public_host) instead of flowing into discovered service URLs.
    """
    value = (host_header or "").strip()
    if not value:
        return None
    if any(c in value for c in (" ", "/", "?", "#", "@", "\\")):
        return None
    if value.startswith("["):
        # Bracketed IPv6, optionally followed by :port.
        end = value.find("]")
        if end < 0:
            return None
        ip_part = value[1:end]
        rest = value[end + 1:]
        if rest and (not rest.startswith(":") or not rest[1:].isdigit()):
            return None
        try:
            ipaddress.ip_address(ip_part)
        except ValueError:
            return None
        return ip_part
    if value.count(":") > 1:
        # Unbracketed IPv6 or garbage — only the [::1] form is accepted.
        return None
    host, sep, port = value.partition(":")
    if sep and not port.isdigit():
        return None
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    if _HOSTNAME_RE.match(host):
        return host
    return None


@router.get("/services", response_model=list[DiscoveredService])
def get_homepage_services(request: Request, _username: str = Depends(get_current_user)):
    public_host = _parse_public_host(request.headers.get("host", ""))
    return discover_services(public_host=public_host)
