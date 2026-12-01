# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 1.0.x   | :white_check_mark: |
| < 1.0   | :x:                |

Only the latest `1.0.x` release is supported with security updates.

## Reporting a Vulnerability

**Do not open a public issue for security vulnerabilities.**

Please report vulnerabilities privately via the repository's
[Security Advisories](https://github.com/mubaid/systemhelm/security/advisories/new)
(private disclosure). No account email or other contact channel is required.

We will acknowledge your report within 7 days on a best-effort basis and keep
you informed as a fix is prepared. There is no formal paid bounty program;
severity and response time are handled best effort (acknowledgement within
7 days, fix timeline depends on severity).

## Scope Notes

SystemHelm's production service runs as **root** (see `deploy/systemhelm.service`)
to execute privileged system operations (PAM authentication, systemd services,
APT packages, Docker, WireGuard, and user management), while file-manager
operations run inside isolated, privilege-dropped worker subprocesses under the
logged-in user's UID/GID. Reporters should treat any authentication bypass,
TOTP/session replay, path-jail escape, privilege escalation, or unauthenticated
RCE as critical.

Out of scope: social engineering, physical access, and vulnerabilities in the
underlying OS or third-party packages without a SystemHelm-specific exploit path.
