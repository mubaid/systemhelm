<div align="center">

# SystemHelm

**Your entire Debian / Ubuntu / DietPi server in one fast, zero-bloat web cockpit.**

Monitor live telemetry, stream journald logs, manage Docker & WireGuard, run APT upgrades, preview media/Markdown files, and drop into a full WebGL terminal — secured with Linux PAM + TOTP 2FA.

[![Release](https://img.shields.io/badge/release-v1.0.0-2563eb?style=for-the-badge)](https://github.com/mubaid/systemhelm/releases/tag/v1.0.0)
[![License: MIT](https://img.shields.io/badge/license-MIT-10b981?style=for-the-badge)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?style=for-the-badge&logo=python&logoColor=white)](pyproject.toml)
[![React 19](https://img.shields.io/badge/react-19-087ea4?style=for-the-badge&logo=react&logoColor=white)](frontend/package.json)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)

[Quick Install](#-30-second-install) • [Why SystemHelm](#-why-systemhelm) • [Features](#-features) • [Security](#-security-architecture) • [API & Metrics](#-api--observability) • [Development](#-development)

</div>

---

## ⚡ 30-Second Install

Run one command on any **Debian, Ubuntu, or DietPi** host (no external database, no Docker required to run SystemHelm):

```bash
curl -fsSL https://raw.githubusercontent.com/mubaid/systemhelm/main/install.sh | sudo bash
```

Open **`http://<your-server-ip>:5252`** and sign in with your normal Linux SSH username and password.

> **Uninstall cleanly anytime:** `sudo bash /opt/systemhelm/uninstall.sh`

---

## 🚀 Why SystemHelm?

Most server panels are either bloated Java/PHP stacks or read-only metric pages that still force you back into SSH. **SystemHelm** is built to replace 90% of your SSH sessions with a single lightweight systemd service:

- **Zero external dependencies** — Runs directly on Python + SQLite (WAL mode) + prebuilt React static assets. No Redis, no Postgres, no container runtime overhead.
- **Real Linux permissions, not root-for-everything** — File manager operations execute inside isolated, privilege-dropped worker subprocesses under the *logged-in* user's UID/GID.
- **Built-in multi-type File Viewer** — Click any file to preview rendered **Markdown**, zoom/rotate **images**, seek **videos & audio** (HTTP `Range`), read **PDFs**, inspect **JSON/CSV tables**, or switch to **Edit** in one click.
- **Production-hardened out of the box** — TOTP 2FA with recovery codes, single-use rotating refresh tokens with replay detection, CSRF protection, sliding rate limits, and an instant admin kill switch.

---

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

### 📊 Live Telemetry & Logs
- **Real-time Dashboard** — CPU, temperature, RAM, swap, disk I/O, and uptime streamed over SSE
- **Systemd Journal** — Filter by unit, priority, boot, or search term with live streaming
- **Processes & Services** — Sort processes by resource usage, kill PIDs, and start/stop/enable systemd units & timers
- **Custom Homepage** — Pin your favorite self-hosted services and quick links

</td>
<td width="50%" valign="top">

### 🖥️ Terminal & Files
- **WebGL Terminal** — Full `xterm.js` interactive shell over WebSocket with one-time tickets and clean session takeover
- **Multi-Type File Viewer** — Preview Markdown, PNG/JPG/SVG/WebP, MP4/WebM video, MP3/FLAC audio, PDF, JSON, CSV/TSV, and code
- **Full File Operations** — Upload (up to 50 MB streamed), multi-file ZIP download, archive/extract (`zip`, `tar`, `gz`), chmod, rename, edit
- **User-Isolated Execution** — Runs under the authenticated user's UID/GID via isolated subprocesses

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 🐳 Infrastructure & Packages
- **Docker** — Manage containers (start/stop/restart/pause/live logs/stats/inspect), images (pull/remove), networks, and volumes
- **WireGuard VPN** — Server status, peer creation, instant QR codes, `.conf` downloads, and handshake tracking
- **APT & `.deb` Installer** — Non-interactive live-streamed `apt-get` upgrades, selective package upgrades, and local/URL `.deb` installs
- **Storage & Firewall** — Disk partitions, SMART health, and UFW rule management

</td>
<td width="50%" valign="top">

### 🔐 Auth, Automation & Ops
- **PAM + TOTP 2FA** — Sign in with Linux accounts, enroll authenticator apps via QR code, and keep 10 single-use recovery codes
- **Cron, SSH Keys & Scripts** — Manage cron schedules, `authorized_keys`, and reusable bash scripts
- **Security & Self-Upgrade** — Lynis security scans, one-click self-upgrades with detached supervision, and `/etc/systemhelm/disabled` kill switch
- **Observability** — Deep `/api/health`, `X-Request-ID` tracing, structured JSON journald logs, and `/api/metrics/prometheus`

</td>
</tr>
</table>

---

## 🛡️ Security Architecture

SystemHelm is designed for single-host and homelab-to-production Linux servers where security cannot be an afterthought:

| Layer | Mechanism |
|-------|-----------|
| **Authentication** | Linux PAM + `httpOnly`, `SameSite=Strict` JWT cookies + TOTP 2FA (Fernet-encrypted secrets via HKDF) |
| **Session Hygiene** | Single-use refresh token rotation with persisted replay detection in WAL-mode SQLite |
| **CSRF & Origin** | Double-submit `X-CSRF-Token` validation on mutations; strict `Origin`/`Referer` verification on WebSockets |
| **Privilege Isolation** | File operations run in privilege-dropped `_fm_worker` subprocesses (`SCM_RIGHTS` fd-passing); PTYs spawn via `pty.openpty()` + `subprocess.Popen` (no `pty.fork()` in threaded workers) |
| **Abuse Protection** | Cross-worker SQLite sliding-window rate limits on login, MFA, uploads, power, APT, and Docker endpoints |
| **Service Hardening** | `PrivateTmp=true`, `NoNewPrivileges=true`, `ProtectKernelTunables=true`, `UMask=0027`, mandatory `SYSTEMHELM_JWT_SECRET` check at startup |

---

## 📡 API & Observability

SystemHelm exposes a clean REST + SSE + WebSocket API under `/api/*` and `/ws/*`:

- **Health Check**: `GET /api/health` verifies state-directory writability, SQLite WAL `PRAGMA quick_check`, free disk space, and event-loop lag (returns `503` if degraded).
- **Metrics (Admin)**:
  - `GET /api/metrics` — Aggregated multi-worker counters, latency buckets, active SSE/terminal counts, and recent background jobs.
  - `GET /api/metrics/prometheus` — Ready-to-scrape Prometheus text exposition (`text/plain; version=0.0.4`).
- **Core Endpoints**: `/api/auth/*`, `/api/auth/mfa/*`, `/api/system/*`, `/api/files/*` (including `Range`-capable `/api/files/preview`), `/api/apt/*`, `/api/docker/*`, `/api/wireguard/*`, `/api/services/*`, `/api/logs/*`, `WS /ws/terminal`.

---

## 🔧 Configuration

Settings live in `/opt/systemhelm/.env` in production (created automatically by `deploy/setup.sh`):

| Variable | Default | Description |
|----------|---------|-------------|
| `SYSTEMHELM_JWT_SECRET` | *(required)* | Secret key for JWT & MFA secret encryption (app refuses to start with default) |
| `SYSTEMHELM_BROWSE_ROOT` | *(required)* | File manager root jail (e.g., `/home`, `/srv`, or `/`) |
| `SYSTEMHELM_ADMIN_USERS` | *(empty)* | Comma-separated Linux usernames granted admin access |
| `SYSTEMHELM_ACCESS_TOKEN_MINUTES` | `30` | JWT access-token lifetime (`setup.sh` sets `1440` in `.env`) |
| `SYSTEMHELM_REFRESH_IDLE_HOURS` | `720` | Sliding inactivity timeout before re-login |
| `SYSTEMHELM_REFRESH_ABSOLUTE_DAYS` | `30` | Hard session ceiling regardless of activity |
| `SYSTEMHELM_COOKIE_SECURE` | `false` | Set `true` behind HTTPS reverse proxies |
| `SYSTEMHELM_ALLOWED_ORIGIN` | *(empty)* | Optional explicit CORS / WebSocket origin allowlist |

---

## 💻 Development

### Manual Setup

```bash
git clone https://github.com/mubaid/systemhelm.git
cd systemhelm

# Backend
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Frontend
cd frontend && npm install && npm run build && cd ..

# Run dev server
export SYSTEMHELM_JWT_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
export SYSTEMHELM_BROWSE_ROOT=/
export SYSTEMHELM_ADMIN_USERS=$(whoami)
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 5252 --reload
```

### Tests & Deploy

```bash
# Backend lint + tests (270 tests)
.venv/bin/ruff check backend/app
.venv/bin/pytest -q

# Frontend tests + production bundle
cd frontend && npm test && npm run build

# Build & deploy to local systemd service (/opt/systemhelm)
sudo bash deploy/deploy.sh
```

---

## 📄 License

Distributed under the **MIT License** — see [`LICENSE`](LICENSE) for details.
If you use, fork, or build on SystemHelm, please keep the copyright and license notice intact.

<div align="center">
  <sub>Built with FastAPI, React 19, Tailwind CSS v4, and SQLite WAL.</sub>
</div>
