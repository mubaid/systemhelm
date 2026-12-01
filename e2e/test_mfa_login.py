#!/usr/bin/env python3
"""End-to-end check for TOTP two-factor login.

Drives the real built bundle in a real browser against a real uvicorn
instance: enroll through the Security page UI, then sign in with password +
authenticator code. PAM is stubbed (never used for real, per the project rule)
by replacing authenticate_user in the two API modules that call it; everything
below that boundary — the store, the JWT types, the rate limiter, the SPA — is
the production implementation.

Run it from the repo root:

    cd frontend && npm run build && cd ..
    e2e/.venv/bin/python e2e/test_mfa_login.py

Artifacts land in e2e/artifacts/:

    mfa-report.json           machine-readable result of every check
    mfa-*.png                 enrollment, code step, recovery codes
    mfa-state.json            the fixture secret, for reproducing a run by hand
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

REPO = Path(__file__).resolve().parent.parent
E2E_DIR = REPO / "e2e"
FIXTURES = E2E_DIR / "fixtures"
ARTIFACTS = E2E_DIR / "artifacts"
STATE = FIXTURES / "mfa-state"
BROWSE_ROOT = FIXTURES / "mfa-browse"

JWT_SECRET = "e2e-local-secret-not-a-real-deployment"
TEST_USER = "root"
TEST_PASSWORD = "e2e-mfa-password"
CSRF_TOKEN = "e2e-csrf-token"
PORT = 5432
BASE_URL = f"http://127.0.0.1:{PORT}"

# 8 characters drawn from a 32-symbol alphabet, shown as XXXX-XXXX.
RECOVERY_PATTERN = re.compile(r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")
SECRET_PATTERN = re.compile(r"^[A-Z2-7]{16,}$")

# Every credential route gets 5 attempts per 300s window; the sixth must be refused.
RATE_WINDOW_MAX = 5


class Checks:
    """Collects pass/fail records so one failure does not hide the rest."""

    def __init__(self) -> None:
        self.results: list[dict] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append({"name": name, "ok": bool(ok), "detail": str(detail)})
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
        return bool(ok)

    @property
    def failed(self) -> list[dict]:
        return [r for r in self.results if not r["ok"]]


def server_python() -> str:
    """The project's own venv — where FastAPI, pyotp and the auth layer live."""
    return os.environ.get("E2E_SERVER_PYTHON", str(REPO / ".venv" / "bin" / "python"))


def server_env(extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env.update({
        "SYSTEMHELM_JWT_SECRET": JWT_SECRET,
        "SYSTEMHELM_BROWSE_ROOT": str(BROWSE_ROOT),
        "SYSTEMHELM_ADMIN_USERS": TEST_USER,
        "SYSTEMHELM_ENV": "test",
        "SYSTEMHELM_STATE_DIR": str(STATE),
        "PYTHONPATH": str(REPO),
        "E2E_MFA_USER": TEST_USER,
        "E2E_MFA_PASSWORD": TEST_PASSWORD,
    })
    if extra:
        env.update(extra)
    return env


def free_port(preferred: int) -> int:
    for candidate in [preferred, *range(5432, 5470)]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError("no free port for the test server")


LAUNCHER = textwrap.dedent("""
    import os
    import uvicorn
    import backend.app.main as app_module
    import backend.app.api.auth as auth_api
    import backend.app.api.mfa as mfa_api

    USER = os.environ["E2E_MFA_USER"]
    PASSWORD = os.environ["E2E_MFA_PASSWORD"]

    def fake_authenticate_user(username, password):
        return username == USER and password == PASSWORD

    auth_api.authenticate_user = fake_authenticate_user
    mfa_api.authenticate_user = fake_authenticate_user

    uvicorn.run(app_module.app, host="127.0.0.1",
                port=int(os.environ["E2E_PORT"]), log_level="warning")
""")


def start_server(port: int) -> subprocess.Popen:
    log = open(ARTIFACTS / "mfa-server.log", "wb")
    proc = subprocess.Popen(
        [server_python(), "-c", LAUNCHER],
        cwd=str(REPO), env=server_env({"E2E_PORT": str(port)}),
        stdout=log, stderr=subprocess.STDOUT,
    )
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early; see {ARTIFACTS / 'mfa-server.log'}")
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("server did not become healthy")


def stop_server(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def gen_code(secret: str, step_offset: int = 0) -> str:
    """Compute a valid code the same way an authenticator app would."""
    code = textwrap.dedent(f"""
        import time, pyotp
        print(pyotp.TOTP({secret!r}).at(int(time.time()) + {step_offset} * 30))
    """)
    out = subprocess.run([server_python(), "-c", code], cwd=str(REPO),
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def http_request(path: str, payload: dict | None = None, cookies: str = "",
                 csrf: bool = False, authorization: str = ""):
    """Returns (status, json, set_cookie_headers)."""
    headers = {}
    if csrf:
        headers["X-CSRF-Token"] = CSRF_TOKEN
    if cookies:
        headers["Cookie"] = cookies
    if authorization:
        headers["Authorization"] = authorization
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body, status, cookies_out = resp.read().decode(), resp.status, resp.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as err:
        body, status, cookies_out = err.read().decode(), err.code, err.headers.get_all("Set-Cookie") or []
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        parsed = {"raw": body}
    return status, parsed, cookies_out


def http_post(path: str, payload: dict, **kwargs):
    return http_request(path, payload=payload, **kwargs)


def http_get(path: str, **kwargs):
    return http_request(path, payload=None, **kwargs)


def cookie_of(set_cookie_headers: list[str], name: str) -> str | None:
    for header in set_cookie_headers:
        if header.startswith(f"{name}="):
            return header.split(";")[0]
    return None


def check_expect(checks: Checks, name: str, assertion) -> bool:
    """Record a playwright expect() as a check instead of aborting the run."""
    try:
        assertion()
    except AssertionError as err:
        return checks.check(name, False, str(err).splitlines()[0][:200])
    return checks.check(name, True)


def main() -> int:
    checks = Checks()
    port = free_port(PORT)
    global BASE_URL
    BASE_URL = f"http://127.0.0.1:{port}"

    if ARTIFACTS.exists():
        shutil.rmtree(ARTIFACTS)
    ARTIFACTS.mkdir(parents=True)
    for stale in (STATE, BROWSE_ROOT):
        if stale.exists():
            shutil.rmtree(stale)
    BROWSE_ROOT.mkdir(parents=True)
    (ARTIFACTS / "mfa-server.log").touch()

    if not (REPO / "backend" / "app" / "static" / "index.html").exists():
        print("FATAL: backend/app/static is not built. Run `cd frontend && npm run build` first.")
        return 2

    proc = start_server(port)
    console_errors: list[str] = []
    js_errors: list[str] = []
    secret = ""
    recovery_codes: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: js_errors.append(str(e)))

            # ---- session established the way the existing suite does ----
            mint = textwrap.dedent(f"""
                from backend.app.core.auth import create_access_token, create_refresh_token_pair
                access, _ = create_access_token({TEST_USER!r})
                _, refresh, _, _ = create_refresh_token_pair({TEST_USER!r})
                print(access)
                print(refresh)
            """)
            out = subprocess.run([server_python(), "-c", mint], cwd=str(REPO),
                                 env=server_env(), capture_output=True, text=True, check=True)
            access, refresh = out.stdout.strip().splitlines()[:2]
            session_cookies = f"api_token={access}; csrf_token={CSRF_TOKEN}"
            context.add_cookies([
                {"name": "api_token", "value": access, "url": BASE_URL},
                {"name": "refresh_token", "value": refresh, "url": BASE_URL},
                {"name": "csrf_token", "value": CSRF_TOKEN, "url": BASE_URL},
            ])

            # ---- enrollment through the real Settings page ----
            # domcontentloaded, not networkidle: /settings loads version and env
            # config on mount and would never let the page go idle. The card
            # locators below wait for what matters.
            page.goto(f"{BASE_URL}/settings", wait_until="domcontentloaded")
            card = page.locator("div.bg-gray-900").filter(
                has_text="Two-Factor Authentication").last
            check_expect(checks, "settings page shows the two-factor card",
                         lambda: expect(card.get_by_role("heading",
                                                         name="Two-Factor Authentication")
                                        ).to_be_visible(timeout=20000))
            check_expect(checks, "card reports two-factor as off",
                         lambda: expect(card.get_by_text("Require a time-based code")
                                        ).to_be_visible(timeout=10000))

            card.get_by_role("button", name="Enable two-factor").click()
            expect(card.locator("img[alt^='QR code']")).to_be_visible(timeout=10000)
            secret_nodes = card.locator("code", has_text=SECRET_PATTERN)
            secret = secret_nodes.first.inner_text().strip()
            checks.check("enrollment shows a scannable QR and a base32 secret",
                         bool(secret) and secret_nodes.count() == 1, secret)

            # A wrong code must not activate the staged secret.
            card.locator("input#mfa-code").fill("000000")
            card.get_by_role("button", name="Activate").click()
            check_expect(checks, "a wrong confirmation code is rejected",
                         lambda: expect(card.get_by_text("did not match")).to_be_visible(timeout=10000))
            check_expect(checks, "a wrong confirmation code issues no recovery codes",
                         lambda: expect(page.locator("code", has_text=RECOVERY_PATTERN)
                                       ).to_have_count(0, timeout=5000))

            card.locator("input#mfa-code").fill(gen_code(secret))
            card.get_by_role("button", name="Activate").click()
            recovery_nodes = page.locator("code", has_text=RECOVERY_PATTERN)
            expect(recovery_nodes.first).to_be_visible(timeout=10000)
            recovery_codes = [recovery_nodes.nth(i).inner_text().strip()
                              for i in range(recovery_nodes.count())]
            checks.check("activating issues exactly 10 recovery codes",
                         len(recovery_codes) == 10, str(len(recovery_codes)))
            checks.check("secret is no longer displayed after activation",
                         card.locator("code", has_text=SECRET_PATTERN).count() == 0)
            page.screenshot(path=str(ARTIFACTS / "mfa-recovery-codes.png"), full_page=True)

            status, data, _ = http_get("/api/auth/mfa/status", cookies=session_cookies)
            checks.check("status endpoint reports the enrollment as active",
                         status == 200 and data.get("enabled") is True
                         and data.get("recovery_codes_left") == 10, str(data))

            # ---- step 2: real two-factor login in the browser ----
            context.clear_cookies()
            page.goto(f"{BASE_URL}/login", wait_until="domcontentloaded")
            page.locator("input#username").fill(TEST_USER)
            page.locator("input#password").fill(TEST_PASSWORD)
            page.get_by_role("button", name="Sign In").click()

            expect(page.locator("label[for='code']")).to_be_visible(timeout=10000)
            checks.check("password alone does not create a session",
                         not any(c["name"] == "api_token" for c in context.cookies()))
            checks.check("password step advances to the code step",
                         page.locator("input#code").is_visible())
            checks.check("code step names the account being challenged",
                         TEST_USER in page.locator("p.text-gray-400").first.inner_text())
            page.screenshot(path=str(ARTIFACTS / "mfa-code-step.png"), full_page=True)

            # Wrong code first, so the replay guard has something to remember.
            page.locator("input#code").fill("123456")
            page.get_by_role("button", name="Verify").click()
            expect(page.locator("p.text-red-400")).to_be_visible(timeout=10000)
            checks.check("wrong code is refused and keeps the user signed out",
                         "Invalid second factor" in page.locator("p.text-red-400").inner_text()
                         or page.locator("input#code").is_visible())

            page.locator("input#code").fill(gen_code(secret))
            page.get_by_role("button", name="Verify").click()
            page.wait_for_url("**/dashboard", timeout=15000)
            checks.check("correct code completes the login", "/dashboard" in page.url)
            checks.check("the code step set the session cookies",
                         any(c["name"] == "api_token" for c in context.cookies()))

            page.reload(wait_until="domcontentloaded")
            # The sidebar nav only renders inside ProtectedRoute, so its
            # appearance proves the reload re-authenticated rather than
            # bouncing to /login.
            expect(page.locator("aside nav a").first).to_be_visible(timeout=20000)
            checks.check("session survives a reload", "/dashboard" in page.url, page.url)

            # ---- a recovery code logs in too, exactly once ----
            status, challenge, _ = http_post("/api/auth/login",
                                             {"username": TEST_USER, "password": TEST_PASSWORD})
            checks.check("re-enabled account challenges over HTTP too",
                         status == 200 and challenge.get("status") == "mfa_required",
                         f"{status} {challenge.get('status')}")
            mfa_token = challenge.get("mfa_token", "")

            status, _, set_h = http_post("/api/auth/mfa/verify",
                                         {"mfa_token": mfa_token, "code": recovery_codes[0]})
            checks.check("recovery code logs in", status == 200, str(status))
            checks.check("login over HTTP granted the session cookies",
                         cookie_of(set_h, "api_token") is not None)
            status, _, _ = http_post("/api/auth/mfa/verify",
                                     {"mfa_token": mfa_token, "code": recovery_codes[0]})
            checks.check("a recovery code cannot be used twice", status == 401, str(status))

            # ---- the pending token grants nothing on its own ----
            status, _, _ = http_post("/api/auth/mfa/verify",
                                     {"mfa_token": "not-a-token", "code": gen_code(secret)})
            checks.check("a garbage pending token is refused", status == 401, str(status))
            status, _, _ = http_post("/api/auth/mfa/verify",
                                     {"mfa_token": access, "code": gen_code(secret)})
            checks.check("an access token cannot be replayed as a pending token",
                         status == 401, str(status))
            status, data, _ = http_post("/api/processes/kill", {"pid": 99999},
                                        cookies=session_cookies, csrf=True,
                                        authorization=f"Bearer {mfa_token}")
            checks.check("a pending token cannot authorize an API call",
                         status == 401, str(status))

            # This run deliberately drives 400/401 responses through the SPA, so
            # Chromium's "Failed to load resource" lines are expected noise.
            # Anything else in the console, and every uncaught exception, is not.
            real_errors = [e for e in console_errors
                           if "favicon" not in e.lower()
                           and "failed to load resource" not in e.lower()]
            checks.check("no console errors beyond the driven 4xx",
                         not real_errors, "; ".join(real_errors[:3]))
            checks.check("no uncaught JS errors during the whole run",
                         not js_errors, "; ".join(js_errors[:3]))

            context.close()
            browser.close()

        # ---- rate limiting: restart with a clean bucket so the count is exact ----
        stop_server(proc)
        rate_file = STATE / "rate-limiter.json"
        if rate_file.exists():
            rate_file.unlink()
        proc = start_server(port)

        status, challenge, _ = http_post("/api/auth/login",
                                         {"username": TEST_USER, "password": TEST_PASSWORD})
        mfa_token = challenge.get("mfa_token", "")
        seen = []
        for attempt in range(RATE_WINDOW_MAX + 2):
            code = f"{(100000 + attempt * 7919) % 900000:06d}"
            status, data, _ = http_post("/api/auth/mfa/verify",
                                        {"mfa_token": mfa_token, "code": code})
            seen.append(status)
        checks.check("wrong codes are throttled: 5 attempts then 429",
                     seen[:RATE_WINDOW_MAX] == [401] * RATE_WINDOW_MAX
                     and 429 in seen[RATE_WINDOW_MAX:], str(seen))

        # A user without a second factor must not be pushed through step 2.
        stop_server(proc)
        (STATE / "mfa.json").unlink(missing_ok=True)
        proc = start_server(port)
        status, data, set_h = http_post("/api/auth/login",
                                        {"username": TEST_USER, "password": TEST_PASSWORD})
        checks.check("with no enrollment the login still returns a session directly",
                     status == 200 and data.get("status") == "ok"
                     and cookie_of(set_h, "api_token") is not None, str(status))

        bad = http_post("/api/auth/login", {"username": TEST_USER, "password": "wrong"})
        checks.check("a wrong password never reveals the second factor",
                     bad[0] == 401 and "mfa_token" not in json.dumps(bad[1]), str(bad[0]))
    finally:
        stop_server(proc)

    (ARTIFACTS / "mfa-state.json").write_text(json.dumps({
        "user": TEST_USER,
        "totp_secret": secret,
        "recovery_codes": recovery_codes,
        "base_url": BASE_URL,
    }, indent=2) + "\n")

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_url": BASE_URL,
        "artifacts": sorted(p.name for p in ARTIFACTS.iterdir()),
        "checks": checks.results,
        "passed": len(checks.results) - len(checks.failed),
        "failed": len(checks.failed),
    }
    (ARTIFACTS / "mfa-report.json").write_text(json.dumps(report, indent=2) + "\n")

    print(f"\n{report['passed']} passed, {report['failed']} failed")
    print(f"report: {ARTIFACTS / 'mfa-report.json'}")
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
