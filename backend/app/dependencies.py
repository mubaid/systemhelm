from urllib.parse import urlparse

from fastapi import Request, HTTPException, Depends, status
from backend.app.core.auth import verify_token
from backend.app.schemas import settings

CSRF_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_COOKIE_NAME = "csrf_token"


def get_current_user(request: Request) -> str:
    token = None
    auth_via_cookie = False
    authorization = request.headers.get("Authorization")
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1]
    if not token:
        token = request.cookies.get("api_token")
        auth_via_cookie = True
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    payload = verify_token(token)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    if request.method not in CSRF_SAFE_METHODS:
        csrf_header = request.headers.get("X-CSRF-Token") or request.headers.get("x-csrf-token")
        if auth_via_cookie:
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
            if not csrf_header or not csrf_cookie or csrf_header != csrf_cookie:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token missing or invalid")
        else:
            origin = request.headers.get("Origin")
            referer = request.headers.get("Referer")
            if not origin and not referer:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Origin/Referer required for Bearer auth")
            check_value = origin or referer
            if not _matches_expected_origin(check_value):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-origin request blocked")
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
            if csrf_cookie and (not csrf_header or csrf_header != csrf_cookie):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token missing or invalid")
    request.state.user = payload["sub"]
    return payload["sub"]


def requires_admin(username: str = Depends(get_current_user)) -> str:
    settings.refresh_admin_users()
    if not settings.admin_users:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required. Set SYSTEMHELM_ADMIN_USERS to enable admin features.",
        )
    if username not in settings.admin_users:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User '{username}' is not an admin. Add to SYSTEMHELM_ADMIN_USERS to grant access.",
        )
    return username


def _matches_expected_origin(value: str) -> bool:
    allowed = [settings.allowed_origin] if getattr(settings, "allowed_origin", None) else []
    if not allowed:
        return True
    try:
        parsed = urlparse(value)
        origin_str = f"{parsed.scheme}://{parsed.hostname}"
        if parsed.port and parsed.port not in (80, 443):
            origin_str += f":{parsed.port}"
    except Exception:
        return False
    for a in allowed:
        if a == origin_str:
            return True
    return False
