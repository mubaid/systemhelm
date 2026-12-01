# Changelog

## v1.0.0 (2026-12-01)

First public release of **SystemHelm** under the MIT License.

### Highlights
- **Server & Infrastructure Management**: Live system stats (CPU, RAM, swap, disk, temperature), systemd services & timers, processes, journald log streaming, APT package management, Docker containers/images/networks/volumes, WireGuard, UFW firewall, cron jobs, SSH keys, custom scripts, and web terminal (`xterm.js`).
- **Multi-Type File Manager & Viewer**: Read-only previewer supporting rendered Markdown, images (zoom/rotate), HTML5 video & audio with HTTP `Range` seeking, embedded PDFs, formatted JSON, CSV/TSV tables, and syntax-clean code/text viewing alongside an integrated resizable editor.
- **Security & Multi-Factor Auth**: PAM authentication, sliding/absolute JWT + single-use refresh token rotation with replay detection, CSRF protection, TOTP 2FA with recovery codes, path-jailed file operations in isolated privilege-dropped worker subprocesses, and non-forking PTY spawning.
- **Production Reliability & Observability**: Shared WAL-mode SQLite state across Gunicorn workers, non-blocking async routes/streams, background-job supervision & watchdogs, deep `/api/health` liveness checks, `X-Request-ID` correlation, structured JSON journald events, and `/api/metrics` + `/api/metrics/prometheus`.
