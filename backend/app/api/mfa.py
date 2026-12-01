from fastapi import APIRouter, Depends, HTTPException, Response, status

from backend.app.api.auth import establish_session
from backend.app.core.auth import verify_token
from backend.app.core.pam_auth import authenticate_user
from backend.app.dependencies import get_current_user
from backend.app.schemas import (
    LoginResponse,
    MfaActivateRequest,
    MfaActivateResponse,
    MfaDisableRequest,
    MfaSetupResponse,
    MfaStatusResponse,
    MfaVerifyRequest,
)
from backend.app.services import mfa as mfa_service

router = APIRouter(prefix="/api/auth/mfa", tags=["auth"])

# One message for every rejection on this path. Distinguishing "no enrollment"
# from "wrong code" would tell an attacker which accounts are second-factor
# protected before they had even guessed a password.
_INVALID_CHALLENGE = "Invalid second factor"


@router.post("/verify", response_model=LoginResponse)
def verify(body: MfaVerifyRequest, response: Response):
    payload = verify_token(body.mfa_token, "mfa_pending")
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_INVALID_CHALLENGE)
    username = payload["sub"]
    ok, _reason = mfa_service.verify_code(username, body.code)
    if not ok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_INVALID_CHALLENGE)
    access_expires = establish_session(response, username)
    return LoginResponse(expires_in=access_expires)


@router.get("/status", response_model=MfaStatusResponse)
def get_status(username: str = Depends(get_current_user)):
    return MfaStatusResponse(**mfa_service.status(username))


@router.post("/setup", response_model=MfaSetupResponse)
def setup(username: str = Depends(get_current_user)):
    # Response contains the live secret, so it must never be cached by a proxy
    # or the browser — Cache-Control is set by the route, not the middleware.
    return mfa_service.begin_setup(username)


@router.post("/activate", response_model=MfaActivateResponse)
def activate(body: MfaActivateRequest, username: str = Depends(get_current_user)):
    ok, recovery_codes = mfa_service.activate(username, body.code)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That code did not match. Check your authenticator app and try again.",
        )
    return MfaActivateResponse(enabled=True, recovery_codes=recovery_codes)


@router.post("/disable")
def disable(body: MfaDisableRequest, username: str = Depends(get_current_user)):
    # Turning a second factor off is the one action that must re-prove the first:
    # a stolen access cookie alone must not be able to strip protection.
    if not authenticate_user(username, body.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    ok, _reason = mfa_service.verify_code(username, body.code)
    if not ok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_INVALID_CHALLENGE)
    mfa_service.disable(username)
    return {"status": "ok"}
