import secrets
from fastapi import APIRouter, HTTPException, Request, status, Depends, Response
from backend.app.schemas import LoginRequest, LoginResponse, RefreshResponse, settings
from backend.app.core.auth import (
    create_access_token,
    create_mfa_pending_token,
    create_refresh_token_pair,
    verify_token,
)
from backend.app.core.pam_auth import authenticate_user
from backend.app.dependencies import get_current_user
from backend.app.services import mfa as mfa_service
from backend.app.services.token_store import rotate_refresh_token, revoke_refresh_token, revoke_all_for_user

router = APIRouter(prefix="/api/auth", tags=["auth"])

CSRF_COOKIE_NAME = "csrf_token"
REFRESH_COOKIE_NAME = "refresh_token"


def _require_session_csrf(request: Request) -> None:
    # Session endpoints authenticate via cookies, so they need the same
    # header-vs-cookie comparison as dependencies.get_current_user.
    # Login is exempt (no session exists yet).
    csrf_header = request.headers.get("X-CSRF-Token") or request.headers.get("x-csrf-token")
    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    if not csrf_header or not csrf_cookie or csrf_header != csrf_cookie:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token missing or invalid")


def establish_session(response: Response, username: str) -> int:
    """Issue an access/refresh pair and set all three session cookies.

    Shared with api/mfa.py so the second-factor path cannot build a slightly
    different (and subtly weaker) session than the password path.
    Returns the access token lifetime in seconds.
    """
    access_token, refresh_token, access_expires, _ = create_refresh_token_pair(username)
    response.set_cookie(
        key="api_token",
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=access_expires,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=settings.refresh_absolute_days * 24 * 3600,
        path="/api/auth/refresh",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=secrets.token_hex(32),
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=settings.refresh_absolute_days * 24 * 3600,
        path="/",
    )
    return access_expires


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, response: Response):
    if not authenticate_user(body.username, body.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if mfa_service.is_enrolled(body.username):
        # The password is proved but no session is granted. mfa_token carries
        # the username only and authenticates nothing on its own.
        pending_token, pending_expires = create_mfa_pending_token(body.username)
        return LoginResponse(status="mfa_required", mfa_token=pending_token, expires_in=pending_expires)
    access_expires = establish_session(response, body.username)
    return LoginResponse(expires_in=access_expires)


@router.post("/refresh", response_model=RefreshResponse)
def refresh(
    request: Request,
    response: Response,
):
    _require_session_csrf(request)
    refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token")
    username, new_refresh, _carried_absolute = rotate_refresh_token(refresh_token)
    if not username or not new_refresh:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    new_access, access_expires = create_access_token(username)
    response.set_cookie(
        key="api_token",
        value=new_access,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=access_expires,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=new_refresh,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=settings.refresh_absolute_days * 24 * 3600,
        path="/api/auth/refresh",
    )
    csrf_value = secrets.token_hex(32)
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_value,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=settings.refresh_absolute_days * 24 * 3600,
        path="/",
    )
    return RefreshResponse(access_token=new_access, expires_in=access_expires)


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
):
    _require_session_csrf(request)
    rt = request.cookies.get(REFRESH_COOKIE_NAME)
    if rt:
        revoke_refresh_token(rt)
    payload = verify_token(request.cookies.get("api_token", ""))
    if payload:
        revoke_all_for_user(payload["sub"])
    response.delete_cookie(key="api_token", path="/")
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/api/auth/refresh")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/")
    return {"status": "ok"}


@router.get("/me")
def get_me(username: str = Depends(get_current_user)):
    return {"username": username}
