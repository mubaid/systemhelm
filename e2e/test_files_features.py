#!/usr/bin/env python3
"""End-to-end check for the two /files page features.

1. Multi-select download as ZIP, capped at 50MB of *combined* source size.
2. A resizable (and draggable) file-editor dialog.

This drives the real built bundle through a real browser against a real
uvicorn instance — no mocks, no PAM login: the script mints an access token
with the same secret the server runs under and drops it in as the httpOnly
cookies the SPA expects.

Run it from the repo root:

    e2e/.venv/bin/python e2e/test_files_features.py

Everything it needs is created and torn down by the script (fixture tree,
server, temp state). Artifacts land in e2e/artifacts/:

    report.json          machine-readable result of every check
    editor-*.png         before/after screenshots of the resizable editor
    downloaded.zip       the archive the browser actually received
"""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

REPO = Path(__file__).resolve().parent.parent
E2E_DIR = REPO / "e2e"
FIXTURES = E2E_DIR / "fixtures"
BROWSE_ROOT = FIXTURES / "browse"
ARTIFACTS = E2E_DIR / "artifacts"

JWT_SECRET = "e2e-local-secret-not-a-real-deployment"
ADMIN_USER = "root"
CSRF_TOKEN = "e2e-csrf-token"
MAX_ZIP_BYTES = 50 * 1024 * 1024
PORT = 5399
BASE_URL = f"http://127.0.0.1:{PORT}"

# Fixture content is deterministic so the archive can be checked byte for byte.
TEXT_BLOCK = "systemhelm e2e fixture line\n" * 64
LARGE_BYTES = 30 * 1024 * 1024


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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_fixtures() -> dict[str, Path]:
    """(Re)create the browse tree the test operates on."""
    if FIXTURES.exists():
        shutil.rmtree(FIXTURES)
    if ARTIFACTS.exists():
        shutil.rmtree(ARTIFACTS)  # never report a stale screenshot as current
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (BROWSE_ROOT / "data" / "deep").mkdir(parents=True)
    (BROWSE_ROOT / "empty").mkdir(parents=True)

    files = {
        "notes.txt": BROWSE_ROOT / "notes.txt",
        "config.json": BROWSE_ROOT / "config.json",
        "inner.txt": BROWSE_ROOT / "data" / "inner.txt",
        "deep.bin": BROWSE_ROOT / "data" / "deep" / "deep.bin",
    }
    files["notes.txt"].write_text(TEXT_BLOCK + "notes\n")
    files["config.json"].write_text('{"app": "systemhelm", "feature": "e2e"}\n')
    files["inner.txt"].write_text(TEXT_BLOCK + "inner\n")
    files["deep.bin"].write_bytes(bytes(range(256)) * 64)

    # Two 30MB files: individually fine, 60MB together — that is the case the
    # combined-size cap has to catch.
    for name in ("big-a.bin", "big-b.bin"):
        path = BROWSE_ROOT / name
        with open(path, "wb") as fh:
            block = bytes(range(256)) * 4096  # 1MB, deterministic
            for _ in range(LARGE_BYTES // len(block)):
                fh.write(block)
        files[name] = path
    return files


def server_python() -> str:
    """The project's own venv — where FastAPI/uvicorn and the auth layer live."""
    return os.environ.get("E2E_SERVER_PYTHON", str(REPO / ".venv" / "bin" / "python"))


def server_env() -> dict:
    env = dict(os.environ)
    env.update({
        "SYSTEMHELM_JWT_SECRET": JWT_SECRET,
        "SYSTEMHELM_BROWSE_ROOT": str(BROWSE_ROOT),
        "SYSTEMHELM_ADMIN_USERS": ADMIN_USER,
        # Test mode keeps the token/rate-limiter state inside e2e/fixtures
        # instead of /var/lib/systemhelm, so the run leaves nothing behind.
        "SYSTEMHELM_ENV": "test",
        "SYSTEMHELM_STATE_DIR": str(FIXTURES / "state"),
        "PYTHONPATH": str(REPO),
    })
    return env


def mint_session() -> tuple[str, str]:
    """Mint a real access+refresh pair (PAM is not available in a test run).

    The SPA rotates the access token on the first request of a page load, so a
    fake refresh cookie would bounce the browser straight back to /login.
    """
    code = textwrap.dedent(f"""
        from backend.app.core.auth import create_access_token, create_refresh_token_pair
        access, _ = create_access_token({ADMIN_USER!r})
        _, refresh, _, _ = create_refresh_token_pair({ADMIN_USER!r})
        print(access)
        print(refresh)
    """)
    out = subprocess.run(
        [server_python(), "-c", code], cwd=str(REPO), env=server_env(),
        capture_output=True, text=True, check=True,
    )
    access, refresh = out.stdout.strip().splitlines()[:2]
    return access, refresh


def free_port(preferred: int) -> int:
    for candidate in [preferred, *range(5400, 5430)]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError("no free port for the test server")


def start_server(port: int) -> subprocess.Popen:
    env = server_env()
    log = open(ARTIFACTS / "server.log", "wb")
    proc = subprocess.Popen(
        [server_python(), "-m", "uvicorn", "backend.app.main:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(REPO), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    import urllib.request
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early; see {ARTIFACTS / 'server.log'}")
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("server did not become healthy")


def goto_browse_root(page: Page) -> None:
    page.goto(f"{BASE_URL}/files", wait_until="networkidle")
    # A blown-up render (blank page) would otherwise surface as a 15s timeout
    # on the first locator with no clue why.
    if page.get_by_label("Directory path").count() == 0:
        dump_failure(page, "files page did not render")
    page.get_by_label("Directory path").fill(str(BROWSE_ROOT))
    page.get_by_role("button", name="Go", exact=True).click()
    page.wait_for_selector("tbody tr")
    page.wait_for_function(
        "() => !document.body.innerText.includes('Failed to load directory')")


def csrf_header(context) -> str:
    """The app rotates csrf_token on every refresh, so read the live value."""
    for cookie in context.cookies():
        if cookie["name"] == "csrf_token":
            return cookie["value"]
    raise RuntimeError("no csrf_token cookie in the browser context")


def dump_failure(page: Page, message: str) -> None:
    """Snapshot whatever is on screen so a failure is diagnosable from artifacts."""
    print(f"  !! {message} at {page.url}")
    print("  !! body:", page.inner_text("body")[:400].replace("\n", " | "))
    page.screenshot(path=str(ARTIFACTS / "failure.png"), full_page=True)


def select(page: Page, *names: str) -> None:
    for name in names:
        row = page.locator("tbody tr", has_text=name).first
        row.locator('input[type="checkbox"]').check()


def drag(page: Page, handle, dx: int, dy: int) -> None:
    box = handle.bounding_box()
    assert box, "handle has no bounding box"
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + dx, box["y"] + box["height"] / 2 + dy, steps=12)
    page.mouse.up()


def main() -> int:
    fixtures = build_fixtures()
    port = free_port(PORT)
    global BASE_URL
    BASE_URL = f"http://127.0.0.1:{port}"
    print(f"fixtures: {BROWSE_ROOT}\nserver:   {BASE_URL}")

    proc = start_server(port)
    checks = Checks()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path="/usr/bin/chromium",
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            # A 1600x1000 desktop: big enough that "make the editor bigger"
            # is the thing being tested, not a cramped phone layout.
            context = browser.new_context(viewport={"width": 1600, "height": 1000}, accept_downloads=True)
            access, refresh = mint_session()
            context.add_cookies([
                {"name": "api_token", "value": access, "url": BASE_URL},
                # The app scopes its refresh cookie to /api/auth/refresh;
                # injecting it at "/" would leave two same-named cookies and
                # the stale one wins on the next rotation.
                {"name": "refresh_token", "value": refresh,
                 "domain": "127.0.0.1", "path": "/api/auth/refresh"},
                {"name": "csrf_token", "value": CSRF_TOKEN, "url": BASE_URL},
            ])
            # Start on the fixture directory instead of "/", which is outside
            # the test browse root and would 403 on every page load.
            context.add_init_script(
                "window.localStorage.setItem('systemhelm_last_path', %r);" % str(BROWSE_ROOT))
            page = context.new_page()
            page.set_default_timeout(15000)
            console_errors: list[str] = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: console_errors.append(f"pageerror: {e}"))

            # ---------------------------------------------------------------
            print("\n[1] multi-select ZIP download")
            goto_browse_root(page)
            select(page, "notes.txt", "config.json", "data")
            bar = page.locator("text=/\\d+ selected/").first
            checks.check("selection bar counts the selection", bar.inner_text().strip() == "3 selected",
                         bar.inner_text().strip())
            page.screenshot(path=str(ARTIFACTS / "files-selection.png"))

            with page.expect_download() as download_info:
                page.get_by_role("button", name="Download ZIP").click()
            download = download_info.value
            zip_path = ARTIFACTS / "downloaded.zip"
            download.save_as(str(zip_path))
            checks.check("browser received a zip download", zip_path.exists() and zip_path.stat().st_size > 0,
                         f"{download.suggested_filename} ({zip_path.stat().st_size} bytes)")

            with zipfile.ZipFile(zip_path) as zf:
                names = zf.namelist()
                corrupt = zf.testzip()
                checks.check("archive is intact", corrupt is None, f"testzip={corrupt}")
                # Archive path -> original file. The nested paths matter: a
                # folder must keep its own layout inside the zip.
                members = {
                    "notes.txt": fixtures["notes.txt"],
                    "config.json": fixtures["config.json"],
                    "data/inner.txt": fixtures["inner.txt"],
                    "data/deep/deep.bin": fixtures["deep.bin"],
                }
                checks.check("archive holds every selected file and folder",
                             set(names) == set(members) | {"data/", "data/deep/"}, f"{sorted(names)}")
                mismatched = [n for n, src in members.items()
                              if hashlib.sha256(zf.read(n)).hexdigest() != sha256_file(src)]
                checks.check("archived bytes match the originals (sha256)", not mismatched,
                             f"mismatched: {mismatched}" if mismatched else f"{len(members)} files verified")

            # A second download proves the temp archive is not a one-shot and
            # that repeated use does not leak state between requests.
            with page.expect_download() as second_info:
                page.get_by_role("button", name="Go", exact=True).click()  # refresh the listing
                page.wait_for_selector("tbody tr")
                select(page, "notes.txt", "config.json")
                page.get_by_role("button", name="Download ZIP").click()
            second = ARTIFACTS / "downloaded-second.zip"
            second_info.value.save_as(str(second))
            with zipfile.ZipFile(second) as zf:
                checks.check("a second multi-file download works too",
                             sorted(zf.namelist()) == ["config.json", "notes.txt"], zf.namelist())

            # A single selected file skips the archive entirely.
            with page.expect_download() as single_info:
                page.get_by_role("button", name="Go", exact=True).click()
                page.wait_for_selector("tbody tr")
                select(page, "notes.txt")
                page.get_by_role("button", name="Download ZIP").click()
            single = ARTIFACTS / "downloaded-single.txt"
            single_info.value.save_as(str(single))
            checks.check("a lone selected file is downloaded as itself, not a zip",
                         sha256_file(single) == sha256_file(fixtures["notes.txt"]),
                         f"{single_info.value.suggested_filename} ({single.stat().st_size} bytes)")

            # ---------------------------------------------------------------
            print("\n[2] 50MB combined cap")
            goto_browse_root(page)
            select(page, "big-a.bin", "big-b.bin")
            zip_button = page.get_by_role("button", name="Download ZIP")
            checks.check("Download ZIP is blocked for a 60MB selection", zip_button.is_disabled())
            warning = page.locator("text=exceeds the 50.0 MB ZIP limit")
            checks.check("the over-limit selection is explained in the UI", warning.count() > 0,
                         warning.first.inner_text().strip() if warning.count() else "not shown")
            page.screenshot(path=str(ARTIFACTS / "files-over-limit.png"))

            over_paths = [str(fixtures["big-a.bin"]), str(fixtures["big-b.bin"])]
            check_resp = context.request.post(
                f"{BASE_URL}/api/files/zip/check",
                data={"paths": over_paths},
                headers={"X-CSRF-Token": csrf_header(context)},
            )
            detail = check_resp.json().get("detail", "")
            checks.check("backend pre-check rejects 60MB with 413", check_resp.status == 413, detail)
            checks.check("the 413 explains the limit", "50.0 MB maximum" in detail, detail)

            dl_resp = context.request.get(
                f"{BASE_URL}/api/files/download-zip?paths="
                + "&paths=".join(requests_quote(p) for p in over_paths)
            )
            checks.check("the download endpoint itself rejects 60MB with 413", dl_resp.status == 413,
                         dl_resp.text()[:120])

            under_paths = [str(fixtures["big-a.bin"]), str(fixtures["notes.txt"])]
            ok_resp = context.request.post(
                f"{BASE_URL}/api/files/zip/check",
                data={"paths": under_paths},
                headers={"X-CSRF-Token": csrf_header(context)},
            )
            payload = ok_resp.json()
            checks.check("a 30MB selection passes the pre-check",
                         ok_resp.status == 200 and payload["file_count"] == 2
                         and payload["total_size"] == LARGE_BYTES + fixtures["notes.txt"].stat().st_size,
                         json.dumps(payload))
            checks.check("the pre-check reports the 50MB ceiling", payload.get("max_size") == MAX_ZIP_BYTES,
                         str(payload.get("max_size")))

            blank_resp = context.request.get(f"{BASE_URL}/api/files/download-zip?paths=")
            checks.check("a blank path is rejected, not treated as the server cwd",
                         blank_resp.status == 400, f"{blank_resp.status} {blank_resp.text()[:80]}")

            auth_resp = context.request.get(f"{BASE_URL}/api/files/download-zip?paths=" +
                                            requests_quote("/etc/shadow"))
            checks.check("the zip endpoint still requires auth/jail", auth_resp.status in (401, 403),
                         str(auth_resp.status))

            # ---------------------------------------------------------------
            print("\n[3] resizable editor")
            goto_browse_root(page)
            page.get_by_role("button", name="notes.txt").click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for()
            before = dialog.bounding_box()
            area_before = page.locator("textarea").bounding_box()
            page.screenshot(path=str(ARTIFACTS / "editor-before.png"))
            checks.check("editor opens in a dialog", before is not None,
                         f"{before['width']:.0f}x{before['height']:.0f}")

            # Move first: the dialog opens at ~90% of the viewport, so a move
            # has to happen before the resize test pins it to the edges.
            header = page.locator("div.cursor-move").first
            drag(page, header, -40, -30)
            moved = dialog.bounding_box()
            checks.check("dragging the header moves the dialog",
                         abs(moved["x"] - (before["x"] - 40)) < 3
                         and abs(moved["y"] - (before["y"] - 30)) < 3,
                         f"({before['x']:.0f},{before['y']:.0f}) -> ({moved['x']:.0f},{moved['y']:.0f})")
            checks.check("moving does not change the size",
                         abs(moved["width"] - before["width"]) < 2
                         and abs(moved["height"] - before["height"]) < 2,
                         f"{moved['width']:.0f}x{moved['height']:.0f}")

            # A move past the top-left corner must clamp, not push the dialog
            # (and its Save button) off-screen.
            drag(page, header, -900, -900)
            clamped = dialog.bounding_box()
            checks.check("a move past the viewport edge clamps at 0,0",
                         clamped["x"] == 0 and clamped["y"] == 0,
                         f"({clamped['x']:.0f},{clamped['y']:.0f})")
            drag(page, header, 200, 120)

            corner = page.get_by_role("separator")
            drag(page, corner, 320, 180)
            after = dialog.bounding_box()
            area_after = page.locator("textarea").bounding_box()
            page.screenshot(path=str(ARTIFACTS / "editor-resized.png"))
            checks.check("dragging the corner makes the dialog wider",
                         after["width"] > before["width"] + 100,
                         f"{before['width']:.0f} -> {after['width']:.0f}")
            checks.check("dragging the corner makes the dialog taller",
                         after["height"] > before["height"] + 80,
                         f"{before['height']:.0f} -> {after['height']:.0f}")
            checks.check("a resize past the viewport edge stops at the viewport",
                         after["width"] <= 1600 and after["height"] <= 1000,
                         f"{after['width']:.0f}x{after['height']:.0f}")
            checks.check("the editable text area grew with it",
                         area_after["height"] > area_before["height"] + 80,
                         f"{area_before['height']:.0f}px -> {area_after['height']:.0f}px")
            checks.check("the textarea is not scrolled out of the dialog",
                         area_after["height"] <= after["height"],
                         f"textarea {area_after['height']:.0f} <= dialog {after['height']:.0f}")

            page.get_by_label("Maximize").click()
            full = dialog.bounding_box()
            checks.check("maximize fills the viewport",
                         full["width"] >= 1500 and full["height"] >= 950,
                         f"{full['width']:.0f}x{full['height']:.0f} in a 1600x1000 viewport")
            page.screenshot(path=str(ARTIFACTS / "editor-maximized.png"))
            page.get_by_label("Restore size").click()
            restored = dialog.bounding_box()
            checks.check("restore returns to the pre-maximize size",
                         abs(restored["width"] - after["width"]) < 2 and abs(restored["height"] - after["height"]) < 2,
                         f"{restored['width']:.0f}x{restored['height']:.0f}")

            # Keyboard path: the corner handle is focusable and resizes. It may
            # already sit at the maximum width after the corner drag, so shrink
            # first, then grow back.
            corner.focus()
            width_before_keys = dialog.bounding_box()["width"]
            page.keyboard.press("Shift+ArrowLeft")
            page.keyboard.press("Shift+ArrowLeft")
            width_shrunk = dialog.bounding_box()["width"]
            page.keyboard.press("Shift+ArrowRight")
            page.keyboard.press("Shift+ArrowRight")
            width_after_keys = dialog.bounding_box()["width"]
            checks.check("arrow keys resize the dialog",
                         abs(width_shrunk - width_before_keys + 128) < 2
                         and abs(width_after_keys - width_before_keys) < 2,
                         f"{width_before_keys:.0f} -> {width_shrunk:.0f} -> {width_after_keys:.0f}")

            # Editing still works inside the resized box.
            page.locator("textarea").click()
            page.keyboard.press("Control+End")
            page.keyboard.type("\nE2E EDITOR LINE\n")
            checks.check("the textarea is still editable after resizing",
                         "E2E EDITOR LINE" in page.locator("textarea").input_value())
            page.screenshot(path=str(ARTIFACTS / "editor-edited.png"))

            page.keyboard.press("Escape")
            checks.check("Escape closes the editor", dialog.count() == 0)
            page.screenshot(path=str(ARTIFACTS / "files-page-after.png"), full_page=True)

            real_errors = [e for e in console_errors if "favicon" not in e.lower()]
            checks.check("no console errors during the whole run", not real_errors, "; ".join(real_errors[:3]))

            context.close()
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_url": BASE_URL,
        "browse_root": str(BROWSE_ROOT),
        "artifacts": sorted(p.name for p in ARTIFACTS.iterdir()),
        "checks": checks.results,
        "passed": len(checks.results) - len(checks.failed),
        "failed": len(checks.failed),
    }
    (ARTIFACTS / "report.json").write_text(json.dumps(report, indent=2) + "\n")

    print(f"\n{report['passed']} passed, {report['failed']} failed")
    print(f"report: {ARTIFACTS / 'report.json'}")
    return 1 if report["failed"] else 0


def requests_quote(value: str) -> str:
    from urllib.parse import quote
    return quote(value, safe="")


if __name__ == "__main__":
    sys.exit(main())
