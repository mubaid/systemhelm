# backend/app/services/ AGENTS.md

## OVERVIEW
Business logic layer — psutil monitoring plus subprocess wrappers around systemctl/apt/docker/ufw/wg. Shared multi-worker state (sessions, MFA, rate limits, jobs, streams, metrics, terminal tickets) lives in WAL SQLite via `state_db.py`; a few user-content stores (e.g. `scripts.json`) remain JSON files.

## STRUCTURE
```
backend/app/services/
├── system.py           # get_system_stats/info, get_disk_io — psutil CPU/RAM/temp
├── services.py         # list_services(), control_service() — systemctl (+ user services)
├── processes.py        # list_processes(), kill_process() — psutil, PID < 2 guard, cap 100
├── apt.py              # check_updates(), run_update/upgrade + state file for SSE progress
├── state_db.py         # Shared WAL SQLite schema, read_conn()/write_tx(), legacy JSON migration
├── token_store.py      # Refresh tokens in state_db (atomic rotate + replay detection)
├── mfa.py              # TOTP enrollments in state_db.mfa_users (Fernet-encrypted secrets,
│                       #   one-shot recovery codes, replay guard, --disable CLI)
├── rate_limiter.py     # Sliding-window limiter in state_db.rate_limit_hits
├── security_policy.py  # Kill switch (/etc/systemhelm/disabled) + upload validation (.deb magic)
├── cron.py             # Cron CRUD via crontab parse/write
├── timers.py           # systemd timer list/trigger/enable/disable
├── logs.py             # journalctl queries: entries, units, boots
├── storage.py          # Disks/partitions/mounts, USB detection, mount/format ops
├── smart.py            # SMART data incl. mmc and mdraid arrays
├── users.py            # useradd/usermod/group ops with username/shell validation
├── ssh.py              # authorized_keys list/add/delete + keypair generation
├── docker.py           # docker CLI: containers/images/networks/volumes, log streams
├── wireguard.py        # wg/wg-quick conf parsing, peer CRUD, QR-ready configs
├── firewall.py         # ufw status/rules with port/protocol validation
├── file_manager.py     # Browse/upload/archive/ZIP-download as the logged-in user; spawns
│                       #   privilege-dropped `_fm_worker` instead of changing parent EUID
├── scripts.py          # Stored custom bash scripts (JSON store) + execution
├── apps.py             # Installed-app discovery + uninstall
├── app_store.py        # Catalog from app/data/app_catalog.json, install via apt
├── deb.py              # .deb install from upload or URL, apt-lock checks
├── homepage.py         # Service discovery from listening ports for custom homepage
├── security.py         # Lynis audit scan + pending-update report
├── settings.py         # Parse/edit .env backing /api/settings/env
└── upgrade.py          # Self-upgrade: GitHub releases version check + upgrade runner
```

## WHERE TO LOOK
| Task | File | Notes |
|------|------|-------|
| Add system metric | `system.py` | Extend response model in schemas |
| Add service control action | `services.py` | systemctl wrapper |
| Add process feature | `processes.py` | psutil-based, respect PID < 2 guard |
| Add apt feature | `apt.py` | `bash -c` for stderr redirection, long timeouts |
| Add App Store entry | `app/data/app_catalog.json` | Consumed by `app_store.py` |

## CONVENTIONS
- Most functions are **sync** (not async) — called from async route handlers; apt/stream-guard expose async generators for SSE/streaming responses
- Return types: Pydantic models (`SystemStatsResponse`, `ServiceInfo`, …) or `dict` for operations
- Every `subprocess.run` has an explicit `timeout` parameter
- Input validation helpers (`_validate_*`) guard usernames, shells, ports, package names before shelling out
- `apt.py` uses `bash -c` for commands needing stderr redirection (`2>/dev/null`)
- Process list capped at 100 entries, sorted by CPU% descending
- Kill process guards PID < 2 (protected system processes)
- File operations run as the requesting user in a privilege-dropped `_fm_worker` subprocess when the UID/GID differs; do not add parent-process EUID switching to production paths
- `file_manager.py` ZIP download: `measure_zip_download` (stat-only, for the UI pre-check) and `create_zip_download` (builds the archive in a temp file the caller must unlink). Both are **stateless on purpose** — a server-side "prepared archive" store would break across the 2 gunicorn workers. Sources are opened with `O_NOFOLLOW` under the caller's euid and written from those fds; the 50MB combined cap is enforced on the source bytes before compression

## ANTI-PATTERNS
- Never call subprocess without `timeout` — risks hanging the server
- Never kill PID < 2 — will crash the system
- Never use `shell=True` without explicit reason — `apt.py` uses `bash -c` only for stderr handling
- apt upgrade timeout is 600s (10 min) — do not reduce below 300s
- Don't add process-local dicts or non-atomic JSON for state another worker must see — use `state_db.py` (`read_conn()`/`write_tx()`)
- Don't put a second factor in memory: production runs 2 gunicorn workers, so an in-process enrolled set would let whichever worker has an empty view skip the check
