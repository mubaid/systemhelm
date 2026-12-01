from datetime import datetime, timedelta, timezone
import jwt
from backend.app.schemas import settings

ALLOWED_ALGORITHMS = {"HS256", "HS384", "HS512"}
ACCESS_TOKEN_MAX_MINUTES = 24 * 60  # 24 hours
# Long enough to type a 6-digit code on a phone, short enough that a
# shoulder-surfed pending token is useless before the code changes.
MFA_PENDING_TTL_SECONDS = 300  # 5 minutes


def _encode(username: str, token_type: str, delta: timedelta) -> tuple[str, int]:
    expire = datetime.now(timezone.utc) + delta
    expires_in = int(delta.total_seconds())
    payload = {
        "sub": username,
        "exp": expire,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": datetime.now(timezone.utc),
        "type": token_type,
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_in


def create_access_token(username: str, expires_delta: timedelta | None = None) -> tuple[str, int]:
    delta = expires_delta or timedelta(minutes=settings.jwt_expire_minutes)
    if delta.total_seconds() > ACCESS_TOKEN_MAX_MINUTES * 60:
        delta = timedelta(minutes=ACCESS_TOKEN_MAX_MINUTES)
    return _encode(username, "access", delta)


def create_mfa_pending_token(username: str) -> tuple[str, int]:
    """Mint the intermediate token handed out when a password checks out but a
    second factor is still owed. It carries the username only — nothing but
    /api/auth/mfa/verify accepts it, and it confers no access without a code.
    """
    return _encode(username, "mfa_pending", timedelta(seconds=MFA_PENDING_TTL_SECONDS))


def create_refresh_token_pair(
    username: str, absolute_expires_at: float | None = None
) -> tuple[str, str, int, str]:
    access_token, access_expires = create_access_token(username)
    from backend.app.services.token_store import issue_refresh_token
    refresh_token = issue_refresh_token(username, absolute_expires_at=absolute_expires_at)
    return access_token, refresh_token, access_expires, refresh_token[:48]


def verify_token(token: str, token_type: str = "access") -> dict | None:
    if settings.jwt_algorithm not in ALLOWED_ALGORITHMS:
        return None
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["exp", "iss", "aud", "sub", "iat"]},
        )
        if payload.get("type") != token_type:
            return None
        return payload
    except jwt.PyJWTError:
        return None
