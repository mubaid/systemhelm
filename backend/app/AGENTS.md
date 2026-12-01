# backend/app/ AGENTS.md

## OVERVIEW
FastAPI application package — route aggregation, auth middleware, SPA serving, audit logging.

## STRUCTURE
```
backend/app/
├── main.py              # FastAPI app: 26 router includes, 2 custom middlewares,
│                        #   CORS, SPA catch-all, /api/health, audit logger
├── dependencies.py      # get_current_user (cookie/Bearer + CSRF) + requires_admin
├── api/                 # 26 REST route handlers (one file per domain)
├── core/                # Auth layer (JWT + PAM)
├── data/                # app_catalog.json (App Store catalog, read by services/app_store)
├── services/            # Business logic (psutil, subprocess)
├── schemas/             # Pydantic models + Settings singleton
└── static/              # Built frontend assets (AUTO-GENERATED, never edit)
```

## WHERE TO LOOK
| Task | File | Notes |
|------|------|-------|
| Add new router | `main.py` | Import + `app.include_router(...)` |
| Add auth dependency | `dependencies.py` | `get_current_user` / `requires_admin` via `Depends()` |
| Modify rate limiting / kill switch | `main.py` | `AuditRateLimiterMiddleware`, `RATE_LIMIT_PREFIXES` |
| Modify security headers / CSP | `main.py` | `SecurityHeadersMiddleware.dispatch` |
| Modify SPA serving | `main.py` | `/{full_path:path}` catch-all |
| Change static mount | `main.py` | `/assets` mount point |

## CONVENTIONS
- Router import alias: `from backend.app.api.<name> import router as <name>_router`
- Protected endpoints: `_username: str = Depends(get_current_user)` (underscore suppresses unused warning)
- Admin-gated endpoints: `username: str = Depends(requires_admin)` (checks `SYSTEMHELM_ADMIN_USERS`)
- Middleware addition order in `main.py`: CORS → SecurityHeaders → AuditRateLimiter; Starlette runs last-added first, so AuditRateLimiter sees each request first
- SPA catch-all excludes `api/*` AND `ws/*`: returns 404 for unknown API/WebSocket paths; serves `static/index.html` otherwise
- Static assets mounted at `/assets` only, SPA index served at root
- Audit entries are JSON lines to `/var/log/systemhelm-audit.log` (stderr fallback)

## ANTI-PATTERNS
- Never edit `static/` directly — built from `frontend/` via `npm run build`
- Never add business logic to `main.py` — keep it to wiring/middleware only
- Never expose endpoints without `Depends(get_current_user)` unless intentional (health check, login, `/api/auth/mfa/verify` which authenticates a `mfa_pending` token itself, and the terminal WebSocket which validates its own cookie)
- Never add a pre-session route without a `RATE_LIMITS` entry — it would be unthrottled; see `backend/app/services/AGENTS.md`
