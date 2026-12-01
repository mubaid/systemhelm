# backend/tests/ AGENTS.md

## OVERVIEW
pytest test suite (asyncio auto mode) — covers auth/session/CSRF, the admin authorization matrix, state migration and token locking, file jail, hardened streams, terminal security, and core endpoints. Low-signal getter tests were deleted; E2E is the preferred mechanism for user flows. Many routers still have no endpoint tests.

## STRUCTURE
```
backend/tests/
├── conftest.py        # Sets SYSTEMHELM_ENV=test + SYSTEMHELM_BROWSE_ROOT=/tmp,
│                      #   SYSTEMHELM_ADMIN_USERS=root,testuser; async_client fixture
└── test_*.py          # 19 feature modules: auth/session/CSRF, authz matrix, state
                       #   migration, token locking, file jail, streams, terminal, apt/system/services
```

## WHERE TO LOOK
| Task | File | Notes |
|------|------|-------|
| Add API test | `test_<domain>.py` | Prefer a domain file; existing phase tests cover several areas at once |
| Add fixture | `conftest.py` | Shared fixtures for all tests |
| Mock external call | Test file | Patch at the module under test |

## CONVENTIONS
- `async_client` fixture: `ASGITransport(app=app)` — no real HTTP server
- Auth tests patch `authenticate_user` where it is used (e.g. `backend.app.api.auth`)
- Mark async tests explicitly with `@pytest.mark.asyncio` (asyncio_mode is "auto", but existing files keep the marker — stay consistent)
- Admin-gated tests mint tokens directly: `create_access_token("username", expires_delta=timedelta(...))`
- Test paths are absolute URLs: `"/api/auth/login"`, not relative
- pytest config lives in `pyproject.toml`: `asyncio_mode = "auto"`, `testpaths = ["backend/tests"]`, `pythonpath = ["."]`

## ANTI-PATTERNS
- Never use real PAM auth in tests — always mock `authenticate_user`
- Never create real subprocess calls in tests — mock service functions
- Don't rely on network or `/var/lib/systemhelm` writes — conftest keeps state in tmp paths
