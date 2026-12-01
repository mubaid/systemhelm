# SystemHelm — agent notes

SystemHelm v1.0.0: a Debian/Ubuntu/DietPi server-management web app. FastAPI backend + React 19 SPA, PAM login, TOTP, systemd/apt/Docker/WireGuard/UFW/file manager/web terminal. The product, package, service, and upstream repo are **SystemHelm** (`github.com/mubaid/systemhelm`). Do not look for a root `package.json`; the only frontend manifest is `frontend/package.json`.

## Layout and entrypoints

- `backend/app/main.py` — FastAPI app, middleware, 26 `include_router` calls, health/metrics, SPA fallback.
- `backend/app/api/` — one router per domain; `backend/app/services/` — system/subprocess logic; `backend/app/core/` — PAM + JWT; `backend/app/schemas/__init__.py` — all Pydantic models and the `settings` singleton.
- `backend/app/services/state_db.py` — shared WAL SQLite state layer (see below).
- `frontend/src/App.tsx` — routes; `frontend/src/pages/` — 23 page components; `frontend/src/lib/api.ts` — all API helpers and auth/CSRF interceptors; `frontend/src/types/api.ts` — shared types.
- `frontend` builds to `backend/app/static/` (`vite.config.ts`, `emptyOutDir: true`). That directory is gitignored build output — **never edit it**.
- `deploy/` — production install/upgrade scripts/systemd; `install.sh` — tarball quick installer; `e2e/` — Playwright suites with their own venv.
- Nested `AGENTS.md` files exist for `backend/app/`, `backend/app/core/`, `backend/app/services/`, `backend/tests/`, `frontend/src/`; use them for subsystem detail, but verify counts and storage claims against code.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cd frontend && npm ci
```

Required env for local runs (`conftest.py` supplies test values):

- `SYSTEMHELM_JWT_SECRET` — app exits at startup if left at `dev-secret-change-me`.
- `SYSTEMHELM_BROWSE_ROOT` — no safe default; import raises `RuntimeError` unless set (test env defaults to `/`).
- `SYSTEMHELM_ADMIN_USERS` — comma-separated; if empty, every admin-gated route returns 403, including for otherwise privileged users.

Root `.env.example` lists the managed keys; `backend/app/services/settings.py:MANAGED_KEYS` is the source of truth. Admins edit the same values at `GET/PUT /api/settings/env`.

## Commands

```bash
# Backend dev
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 5252 --reload

# Frontend dev
cd frontend && npm run dev

# Backend checks
.venv/bin/ruff check backend/
.venv/bin/pytest backend/tests -q
.venv/bin/pytest backend/tests/test_auth.py -v     # single file

# Frontend checks (CI runs tsc, lint, test, build in that order)
cd frontend && npx tsc -b && npm run lint && npm test && npm run build
```

CI builds the frontend in the backend job **before** running `pytest`. A fresh backend-only checkout can return `503 {"detail":"Frontend not built"}` until `npm run build` runs. Always invoke the repo venv binaries so tests, ruff, and the server share the same interpreter.

### E2E

```bash
python3 -m venv e2e/.venv && e2e/.venv/bin/pip install -q playwright
e2e/.venv/bin/playwright install chromium

cd frontend && npm run build && cd ..
e2e/.venv/bin/python e2e/test_files_features.py
e2e/.venv/bin/python e2e/test_mfa_login.py

.venv/bin/python e2e/verify_live.py   # checks a deployed service on :5252
```

The two Playwright suites start their own uvicorn servers and write repeatable artifacts under `e2e/artifacts/` (`report.json`, screenshots, `mfa-report.json`). Both drive the built bundle, so run `npm run build` first; neither uses real PAM credentials (they mint JWTs or stub `authenticate_user`). `test_files_features.py` uses `/usr/bin/chromium`; `test_mfa_login.py` enrolls through the real Security page UI.

### Deploy

```bash
sudo bash deploy/deploy.sh     # build frontend + sync backend + restart, always together
sudo bash deploy/setup.sh      # first production install
sudo bash deploy/upgrade.sh    # upgrade an existing install
```

Production runs as root under gunicorn, 2 `UvicornWorker`s, on `0.0.0.0:5252`; dev binds `127.0.0.1:5252`. `setup.sh` installs `/opt/systemhelm/.venv` from `requirements.prod.lock` and fails if the gunicorn shebang does not point at that venv. Production config is `/opt/systemhelm/.env` (chmod 600); `setup.sh` backs it up and preserves it instead of rewriting an existing file. Never copy or move a venv between paths — recreate it in place.

## Architecture and invariants

### Multi-worker state

Production has two workers, so state that must be shared cannot live in a process-local dict or a non-atomic JSON file. Use `backend/app/services/state_db.py` (WAL SQLite, `BEGIN IMMEDIATE`) via `read_conn()`/`write_tx()`:

- `refresh_tokens`, `consumed_refresh_tokens`, `mfa_users`, `rate_limit_hits`, `terminal_tickets`, `terminal_sessions`, `stream_slots`, `background_jobs`, `metrics_counters`.
- DB path: `$SYSTEMHELM_STATE_DIR/state.db`; default `/var/lib/systemhelm`, test default `/tmp/systemhelm-test-state`; tests also override `state_db.DB_PATH`.
- Legacy `refresh_tokens.json` / `mfa.json` are imported once and renamed `*.migrated`.
- Some user-content stores are still JSON (e.g. `scripts.json`, apt progress in `/tmp`), but session, security, rate-limit, job, stream, and metric state belong in `state_db`. Do not add a new JSON/file-backed store for state another worker must see, and do not open a separate SQLite file.

### Auth and CSRF

- Login sets `api_token` (JWT access), `refresh_token` (opaque, single-use rotating), `csrf_token` (JS-readable).
- With TOTP enrolled, login sets **no** cookies and returns `{"status":"mfa_required","mfa_token":...}`. `POST /api/auth/mfa/verify` sets the cookies. `mfa_token` is a 5-minute `type=mfa_pending` JWT accepted only by that route; it authenticates nothing else.
- Cookie-authenticated non-GET requests require `X-CSRF-Token` == `csrf_token`. Bearer auth is also accepted, but mutations require an `Origin` or `Referer` (host-checked against `SYSTEMHELM_ALLOWED_ORIGIN` when that is set) and, if a CSRF cookie exists, a matching header.
- Refresh rotation is atomic and replay-detected in SQLite; idle limit `SYSTEMHELM_REFRESH_IDLE_HOURS`, hard ceiling `SYSTEMHELM_REFRESH_ABSOLUTE_DAYS`. `frontend/src/lib/api.ts` proactively refreshes when the access token has <2 minutes left and retries once on 401.
- `requires_admin` re-reads `SYSTEMHELM_ADMIN_USERS` on every request. Some reads are admin-gated too (Docker inspection/logs/images/networks/volumes/stats, script list/read).

### Rate limiting and credential routes

- `backend/app/services/rate_limiter.py:RATE_LIMITS` is path-based; `main.py` adds composite `user:<u>:ip:<ip>` and `ip:<ip>` keys, including extracting the username from the login body and the `sub` from the `mfa_pending` JWT.
- **Any new pre-session/credential endpoint must add a `RATE_LIMITS` entry and a composite branch in `main.py`.** Otherwise it is completely unthrottled and 6-digit codes can be brute-forced.

### MFA

- TOTP secrets are Fernet-encrypted in `state_db.mfa_users`; the Fernet key is HKDF-derived from `SYSTEMHELM_JWT_SECRET`. Rotating the JWT secret invalidates every enrollment (users re-enroll). Never store a TOTP secret in plaintext or an in-memory enrolled set.
- `/api/auth/mfa/verify` returns the same error for “no enrollment”, “wrong code”, and “replayed code” — do not leak which accounts have 2FA.
- Lockout escape hatch (lost phone and recovery codes):

```bash
sudo sh -c 'cd /opt/systemhelm && set -a && . ./.env && set +a && .venv/bin/python -m backend.app.services.mfa --disable <user>'
```

### Files, terminal, and process safety

- File-manager operations for another UID spawn `backend.app.services._fm_worker` with `subprocess.run(..., user=uid, group=gid, extra_groups=..., timeout=300)`; the parent worker must not call `seteuid`/`setegid` in its multithreaded process. Downloads use `SCM_RIGHTS` fd passing; previews serve an explicit inline MIME allowlist that never includes `text/html`.
- Upload cap is 50 MB; ZIP download is stateless (`POST /api/files/zip/check` then `GET /api/files/download-zip`) with the 50 MB combined cap re-checked on GET, because any worker may serve either request.
- Terminal WebSocket is `/ws/terminal`, authenticated by the `api_token` cookie plus a one-time ticket in `state_db`; PTYs use `pty.openpty()` + `subprocess.Popen`, not `pty.fork()` in a threaded worker.
- Never kill PID < 2 (`backend/app/services/processes.py` guards this). Every subprocess needs an explicit timeout.

### Middleware, kill switch, and health

- Added in `main.py`: CORS (only when `SYSTEMHELM_ALLOWED_ORIGIN` is set) → `SecurityHeadersMiddleware` → `AuditRateLimiterMiddleware`. Starlette runs the last-added first: audit/rate-limit → security headers → CORS → route.
- `/etc/systemhelm/disabled` is a kill switch: non-GET/HEAD/OPTIONS requests return 503. Audit JSON lines go to `/var/log/systemhelm-audit.log` (stderr fallback).
- `GET /api/health` is deep (state dir writable, WAL `quick_check`, disk, event-loop lag; 503 when degraded). `/api/metrics` and `/api/metrics/prometheus` are admin-only.
- SPA catch-all returns 404 for unknown `api/*` and `ws/*`; OpenAPI/docs are disabled unless `SYSTEMHELM_ENABLE_DOCS` is truthy.

## Conventions

- Routers: `prefix="/api/<domain>"`, `tags=["<domain>"]`, one file per domain. Exceptions: terminal mounts `/ws/terminal`; upgrade uses `/api/app`.
- Protected handler: `_username: str = Depends(get_current_user)`; admin: `username: str = Depends(requires_admin)`.
- All Pydantic models live in `backend/app/schemas/__init__.py`; use `HTTPException(status_code=..., detail=...)`, never bare exceptions.
- Frontend: Tailwind v4 utilities only, lucide icons, Recharts, React context (no Redux/Zustand). `strict` is off, but `noUnused*`, `erasableSyntaxOnly`, and `verbatimModuleSyntax` are on.
- Add a page in `pages/<Name>Page.tsx`, register it in `App.tsx`, and add its nav entry in `components/Layout.tsx`.

## Testing policy and anti-patterns

- Project testing policy: do not write unit tests after the code; prefer end-to-end tests and leave a verifiable, repeatable artifact. If a system must be tested in isolation, first list all the ways it can fail.
- Never use real PAM auth in tests — mock `backend.app.api.auth.authenticate_user`. Never let tests write to `/var/lib/systemhelm`; use `tmp_path` and `SYSTEMHELM_STATE_DIR`.
- Never bypass CSRF, never edit `backend/app/static/`, never put business logic in `main.py`, and never use `as any` / `@ts-ignore` in the frontend.
- Tests mint Bearer tokens directly; Bearer mutations need `Origin: http://test`. In `test_authz_matrix.py`, admin assertions use `status != 403` because system dependencies (Docker, systemd units) may be absent in CI.

## Gotchas

- The service runs as root (`User=root`). `setup.sh` creates a `systemhelm` system user, but the unit does not use it — do not assume app files are owned by or run as that user.
- PAM service name is `systemhelm`, config template `deploy/pam.d/systemhelm` → `/etc/pam.d/systemhelm`.
- `deploy/deploy.sh` is the normal way to ship UI changes; building only one half leaves the service serving a stale bundle or backend.
