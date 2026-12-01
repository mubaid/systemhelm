from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from backend.app.schemas import DebInstallResponse
from backend.app.services.deb import install_deb_from_path, check_apt_lock
from backend.app.dependencies import get_current_user, requires_admin
from backend.app.services.security_policy import validate_deb_magic
import asyncio
import tempfile
import os
import httpx
import ipaddress
import socket
import urllib.parse

router = APIRouter(prefix="/api/deb", tags=["deb"])

MAX_DEB_SIZE = 50 * 1024 * 1024  # 50MB

# Reserved/private IP networks for SSRF protection
_PRIVATE_NETWORKS = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]


def _is_private_ip(ip_str: str) -> bool:
    """Check if an IP address is in private/reserved ranges (SSRF protection)."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return True  # Non-parseable IPs are safest to reject
    # Use built-in properties for loopback, link-local, private
    if addr.is_loopback or addr.is_link_local:
        return True
    # ipaddress.is_private covers 10/8, 172.16/12, 192.168/16, fc00::/7
    if addr.is_private:
        return True
    # Manual check for networks not covered by is_private/is_loopback/is_link_local
    for net in _PRIVATE_NETWORKS:
        if addr in net:
            return True
    return False


def _validate_download_url(url: str) -> None:
    """Resolve a URL's hostname and reject if any resolved IP is private/reserved."""
    parsed = urllib.parse.urlparse(url)
    hostname = parsed.hostname
    if not hostname:
        raise HTTPException(status_code=400, detail="Invalid URL: no hostname")

    try:
        addrinfo = socket.getaddrinfo(hostname, None)
    except socket.gaierror as e:
        raise HTTPException(status_code=400, detail=f"Failed to resolve hostname: {e}")

    for family, _type, _proto, _canonname, sockaddr in addrinfo:
        ip_str = sockaddr[0]
        if _is_private_ip(ip_str):
            raise HTTPException(
                status_code=400,
                detail=f"URL resolves to a private/reserved IP ({ip_str}), which is not allowed for security reasons",
            )


@router.get("/lock")
def check_lock(_username: str = Depends(get_current_user)):
    """Check if apt/dpkg is locked by another process."""
    return check_apt_lock()


@router.post("/install", response_model=DebInstallResponse)
async def install_deb_package(
    url: str | None = Form(None),
    file: UploadFile | None = File(None),
    _username: str = Depends(requires_admin),
):
    """Install a .deb package from URL or uploaded file."""
    # Validate input
    if url is None and file is None:
        raise HTTPException(status_code=400, detail="Either url or file must be provided")
    if url is not None and file is not None:
        raise HTTPException(status_code=400, detail="Only one of url or file should be provided")

    deb_path: str | None = None

    try:
        if url:
            # Validate URL format
            if not url.startswith(("http://", "https://")):
                raise HTTPException(status_code=400, detail="URL must start with http:// or https://")

            # Validate URL against SSRF (resolve hostname, check IPs)
            await asyncio.to_thread(_validate_download_url, url)

            # Download the file
            async with httpx.AsyncClient(follow_redirects=True) as client:
                resp = await client.get(url, timeout=300.0)
                resp.raise_for_status()

            content = resp.content
            if not validate_deb_magic(content):
                raise HTTPException(status_code=400, detail="Invalid .deb package: missing ar archive magic")

            with tempfile.NamedTemporaryFile(delete=False, suffix=".deb", mode="wb") as tmp:
                deb_path = tmp.name
                tmp.write(content)

        elif file:
            # Validate file extension
            if not file.filename or not file.filename.endswith(".deb"):
                raise HTTPException(status_code=400, detail="File must be a .deb package")

            content = await file.read()

            if len(content) > MAX_DEB_SIZE:
                raise HTTPException(status_code=413, detail=f"File too large. Maximum size is {MAX_DEB_SIZE // (1024*1024)}MB")

            if not validate_deb_magic(content):
                raise HTTPException(status_code=400, detail="Invalid .deb package: missing ar archive magic")

            with tempfile.NamedTemporaryFile(delete=False, suffix=".deb", mode="wb") as tmp:
                deb_path = tmp.name
                tmp.write(content)

        # Install the package without blocking the event loop
        result = await asyncio.to_thread(install_deb_from_path, deb_path)
        return result

    except httpx.HTTPError as e:
        raise HTTPException(status_code=400, detail=f"Failed to download file: {str(e)}")
    finally:
        # Clean up temp file
        if deb_path and os.path.exists(deb_path):
            os.unlink(deb_path)
