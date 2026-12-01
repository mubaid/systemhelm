#!/bin/bash
set -euo pipefail

SERVICE_NAME="systemhelm"
INSTALL_DIR="/opt/systemhelm"
PURGE=0

if [[ "${1:-}" == "--purge" ]]; then
  PURGE=1
elif [[ $# -gt 0 ]]; then
  echo "Usage: sudo bash uninstall.sh [--purge]"
  echo "  Default: remove service, systemd unit, PAM config, logrotate config, install dir."
  echo "  --purge: additionally remove the systemhelm user, /var/lib/systemhelm/,"
  echo "           the audit log, /etc/systemhelm/disabled, and install backups."
  exit 1
fi

if [ "$(id -u)" -ne 0 ]; then
  echo "Error: Run as root (sudo)"
  exit 1
fi

echo "=== Uninstalling SystemHelm ==="

echo "[1/5] Stopping and disabling service..."
systemctl disable --now "$SERVICE_NAME" 2>/dev/null || true

echo "[2/5] Removing systemd unit..."
rm -f "/etc/systemd/system/${SERVICE_NAME}.service"
systemctl daemon-reload

echo "[3/5] Removing PAM config..."
rm -f "/etc/pam.d/${SERVICE_NAME}"

echo "[4/5] Removing logrotate config..."
rm -f "/etc/logrotate.d/${SERVICE_NAME}"

echo "[5/5] Removing installation directory..."
rm -rf "$INSTALL_DIR"

if [[ "$PURGE" == "1" ]]; then
  echo "[6/6] Purging systemhelm state (--purge)..."
  userdel "$SERVICE_NAME" 2>/dev/null || true
  rm -rf /var/lib/systemhelm
  rm -f /var/log/systemhelm-audit.log*  # prefix-scoped glob: also purges logrotate-rotated logs
  rm -f /etc/systemhelm/disabled
  rmdir /etc/systemhelm 2>/dev/null || true
  for backup in "${INSTALL_DIR}".backup.* "${INSTALL_DIR}".deploy-backup.*; do
    [[ -e "$backup" ]] || continue
    rm -rf -- "$backup"
    echo "  Removed backup: $backup"
  done
  echo "  Purge complete."
fi

echo "Uninstall complete."
