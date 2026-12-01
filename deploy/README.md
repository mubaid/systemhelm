# deploy/

Deployment scripts for SystemHelm. Full docs live in the root README.

- `deploy.sh` — build frontend + sync backend + restart (always together)
- `setup.sh` — production install to `/opt/systemhelm` (writes `.env`)
- `upgrade.sh` — production upgrade (or local via `SYSTEMHELM_SRC_DIR`)
- `uninstall.sh` — remove the installation
- `systemhelm.service` / `pam.d/` — systemd unit / PAM config

Usage: `sudo bash deploy/deploy.sh` (from a checkout) or see root README.

The service binds to `127.0.0.1:5252` (dev) / `0.0.0.0:5252` (prod);
use a reverse proxy for external access. Uninstall: `sudo bash
deploy/uninstall.sh`.
