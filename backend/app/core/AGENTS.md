# backend/app/core/ AGENTS.md

## OVERVIEW
Authentication layer — PAM system auth + JWT access/refresh token management.

## STRUCTURE
```
backend/app/core/
├── pam_auth.py    # authenticate_user() — wraps pamela.authenticate (service="systemhelm")
└── auth.py        # create_access_token(), create_mfa_pending_token(), create_refresh_token_pair(),
                   # verify_token() — PyJWT; three `type` claims: access / mfa_pending
```

## WHERE TO LOOK
| Task | File | Notes |
|------|------|-------|
| Change PAM auth | `pam_auth.py` | 9 lines, wraps `pamela.authenticate` |
| Change JWT claims/expiry | `auth.py` | `sub`/`exp`/`iss`/`aud`/`iat`/`type` claims |
| Change refresh issuance | `auth.py` | `create_refresh_token_pair()` delegates storage to `services/token_store.py` |

## CONVENTIONS
- `authenticate_user(username, password)` returns `bool`, catches `pamela.PAMError`
- PAM service name is `"systemhelm"` (config at `/etc/pam.d/systemhelm`)
- `create_access_token(username, expires_delta=None)` returns `tuple[str, int]` (token, expires_in_seconds); lifetime capped at 24h regardless of config
- `create_mfa_pending_token(username)` returns `(token, 300)` with `type: "mfa_pending"` — the intermediate token for a two-factor login. It carries only the username and is accepted by exactly one route (`/api/auth/mfa/verify`); it is TTL-bounded rather than single-use-burned, because it authorizes nothing without a live code.
- `create_refresh_token_pair(username, absolute_expires_at=None)` returns `(access_token, refresh_token, access_expires, refresh_id_prefix)`
- `verify_token(token, token_type="access")` returns `dict | None`; enforces exp/iss/aud/sub/iat plus a `type` claim match (access tokens can't be replayed as refresh or as mfa_pending, or vice versa); catches `JWTError` silently
- Algorithms restricted to `ALLOWED_ALGORITHMS = {HS256, HS384, HS512}`; issuer/audience hardcoded to `systemhelm` / `systemhelm-api`
- Settings sourced from `backend.app.schemas.settings` (env vars with defaults)

## ANTI-PATTERNS
- Never hardcode JWT secret — use `settings.jwt_secret_key`
- Never expose `pamela` directly to the API layer — always through `authenticate_user()`
- Default secret `"dev-secret-change-me"` is for development only — app exits at startup if unchanged
