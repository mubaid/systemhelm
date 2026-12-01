# Contributing to SystemHelm

Thanks for considering a contribution! This is a concise guide; the in-repo
`AGENTS.md` files hold detailed project conventions.

## Development Setup

Backend (Python 3.10+, project-local venv):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Frontend (Node, from `frontend/`):

```bash
cd frontend
npm ci
```

Local dev needs at minimum:

```bash
export SYSTEMHELM_JWT_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export SYSTEMHELM_BROWSE_ROOT=/home
export SYSTEMHELM_ADMIN_USERS="<your-linux-username>"
```

## Test Commands

```bash
pytest backend/tests -v        # backend suite (from repo root)
cd frontend && npm run lint    # eslint
cd frontend && npm test        # vitest run
cd frontend && npm run build   # type-check + production build to backend/app/static/
```

All of the above must be green before opening a PR.

## Commit Style

We use [Conventional Commits](https://www.conventionalcommits.org/):

- `feat(api): ...`, `fix(auth): ...`, `chore(release): ...`, `docs: ...`, `test: ...`
- Keep commits focused; one logical change per commit.

## PR Expectations

- Tests green (backend + frontend lint/test/build).
- No secrets, tokens, or private host data in code, logs, or fixtures.
- Match existing conventions (see root `AGENTS.md`): no business logic in
  `main.py`, never edit `backend/app/static/` by hand, CSRF protection intact.
- Describe what changed, how it was verified, and any follow-ups.
