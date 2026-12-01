#!/usr/bin/env python3
"""Verify the deployed systemhelm service, not the checkout.

The E2E suite proves the features work in this source tree. This script proves
the *running* service (systemd unit, /opt/systemhelm install dir, the bundle it
actually serves) answers the new endpoints: it mints a real session with the
production secret, sizes a real selection and downloads a real ZIP through
127.0.0.1:5252, then checks the archive byte for byte.

    .venv/bin/python e2e/verify_live.py [--base-url http://127.0.0.1:5252]
"""

import argparse
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ENV_FILE = Path(os.environ.get("SYSTEMHELM_ENV_FILE", "/opt/systemhelm/.env"))
BROWSER = os.environ.get("SYSTEMHELM_BROWSE_ROOT_HINT")


def load_env(path: Path) -> dict:
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"')
    return values


SKIP_DIRS = {"/proc", "/sys", "/dev", "/run", "/snap", "/var/lib/docker"}
MAX_ENTRIES = 20000  # bounded walk: "/" is a big tree and this is a smoke check


def pick_files(root: Path, count: int) -> list[Path]:
    """A few small regular files from the live browse root.

    Bounded breadth-first scan — the production browse root is "/", so an
    unbounded rglob would walk the whole filesystem.
    """
    picked: list[Path] = []
    queue = [root]
    seen = 0
    while queue and len(picked) < count and seen < MAX_ENTRIES:
        current = queue.pop(0)
        try:
            entries = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen > MAX_ENTRIES or len(picked) >= count:
                break
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    if str(entry) not in SKIP_DIRS:
                        queue.append(entry)
                    continue
                st = entry.stat()
                if 0 < st.st_size < 200_000:
                    picked.append(entry)
            except OSError:
                continue
    return picked


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5252")
    args = parser.parse_args()

    env = load_env(ENV_FILE)
    secret = env["SYSTEMHELM_JWT_SECRET"]
    issuer = "systemhelm"
    audience = "systemhelm-api"
    admin = env.get("SYSTEMHELM_ADMIN_USERS", "").split(",")[0].strip()
    root = Path(BROWSER or env.get("SYSTEMHELM_BROWSE_ROOT", "/"))

    now = datetime.now(timezone.utc)
    token = __import__("jwt").encode(
        {"sub": admin, "exp": now + timedelta(minutes=10), "iss": issuer,
         "aud": audience, "iat": now, "type": "access"},
        secret, algorithm=env.get("SYSTEMHELM_JWT_ALGORITHM", "HS256"),
    )
    client = httpx.Client(base_url=args.base_url, timeout=30,
                          headers={"X-CSRF-Token": "live-verify"})
    client.cookies.set("api_token", token, domain="127.0.0.1")
    client.cookies.set("csrf_token", "live-verify", domain="127.0.0.1")

    failures = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
        if not ok:
            failures.append(name)

    health = client.get("/api/health")
    check("service is healthy", health.status_code == 200, health.text.strip())

    bundle = client.get("/login").text
    match = re.search(r'/?assets/index-[A-Za-z0-9_-]+\.js', bundle)
    js = match.group(0).lstrip("/") if match else ""
    asset = client.get("/" + js) if js else httpx.Response(500)
    check("served bundle contains the new file-manager UI",
          asset.status_code == 200 and "Download ZIP" in asset.text and "Restore size" in asset.text,
          js or "no bundle found")

    files = pick_files(root, 3)
    if not files:
        check("found sample files in the browse root", False, f"none under {root}")
        return 1
    paths = [str(p) for p in files]
    check("found sample files in the browse root", True, ", ".join(p.name for p in files))

    check_resp = client.post("/api/files/zip/check", json={"paths": paths})
    detail = check_resp.json() if check_resp.headers.get("content-type", "").startswith("application/json") else {}
    expected_total = sum(p.stat().st_size for p in files)
    check("POST /api/files/zip/check sizes a real selection",
          check_resp.status_code == 200 and detail.get("total_size") == expected_total
          and detail.get("max_size") == 50 * 1024 * 1024,
          json.dumps(detail))

    zip_resp = client.get("/api/files/download-zip",
                          params=[("paths", p) for p in paths])
    ok_zip = zip_resp.status_code == 200
    check("GET /api/files/download-zip returns a zip", ok_zip,
          f"{zip_resp.status_code}, {len(zip_resp.content)} bytes, "
          f"{zip_resp.headers.get('content-type')}, "
          f"{zip_resp.headers.get('content-disposition')}")
    if ok_zip:
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
            check("live archive is intact", zf.testzip() is None)
            digests = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files
            }
            mismatched = [n for n, d in digests.items()
                          if n in zf.namelist()
                          and hashlib.sha256(zf.read(n)).hexdigest() != d]
            check("live archive matches the originals", not mismatched and len(digests) == len(files),
                  f"{zf.namelist()}")

    empty = client.get("/api/files/download-zip")
    check("download endpoint rejects an empty selection",
          empty.status_code in (400, 422), str(empty.status_code))

    missing = client.get("/api/files/download-zip",
                         params=[("paths", "/nonexistent-systemhelm-verify-path")])
    check("download endpoint reports a missing path as 404", missing.status_code == 404,
          f"{missing.status_code} {missing.text[:80]}")

    print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'live deployment verified'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
