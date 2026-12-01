#!/bin/bash
set -euo pipefail

SERVICE_NAME="systemhelm"
REPO_URL="${SYSTEMHELM_REPO_URL:-https://github.com/mubaid/systemhelm}"
BRANCH="${SYSTEMHELM_BRANCH:-main}"

echo "=== SystemHelm Upgrader ==="

if [[ $EUID -ne 0 ]]; then
  echo "Error: This script must be run as root (sudo)"
  exit 1
fi

# Self-locate the install directory from the script's own location
SCRIPT_PATH="$(readlink -f "$0" 2>/dev/null || realpath "$0" 2>/dev/null || echo "$0")"
INSTALL_DIR="$(dirname "$SCRIPT_PATH")"

# If running from pipe (no script on disk), scan standard locations
if [[ ! -f "$INSTALL_DIR/.env" || ! -d "$INSTALL_DIR/backend" ]]; then
  INSTALL_DIR=""
  for dir in /opt/systemhelm /usr/local/systemhelm /srv/systemhelm; do
    if [[ -f "$dir/.env" && -d "$dir/backend" ]]; then
      INSTALL_DIR="$dir"
      break
    fi
  done
fi

if [[ -z "$INSTALL_DIR" ]]; then
  echo "Error: Cannot find SystemHelm installation."
  echo "Looked in: /opt/systemhelm, /usr/local/systemhelm, /srv/systemhelm"
  echo "Run directly from install dir: sudo bash /path/to/systemhelm/upgrade.sh"
  exit 1
fi

echo "  Found installation: $INSTALL_DIR"

# Fail fast on a bad local source (before taking the backup below).
if [[ -n "${SYSTEMHELM_SRC_DIR:-}" ]]; then
  [[ -d "$SYSTEMHELM_SRC_DIR/backend" && -d "$SYSTEMHELM_SRC_DIR/frontend" && -f "$SYSTEMHELM_SRC_DIR/pyproject.toml" ]] \
    || { echo "Error: SYSTEMHELM_SRC_DIR must be a SystemHelm checkout: $SYSTEMHELM_SRC_DIR"; exit 1; }
fi

BACKUP_DIR="${INSTALL_DIR}.backup.$(date +%Y%m%d_%H%M%S)"
echo "[1/6] Backing up current installation..."
cp -a "$INSTALL_DIR" "$BACKUP_DIR"
echo "  Backup: $BACKUP_DIR"
# Prune old backups, keeping the newest 3 (by timestamp sort).
mapfile -t OLD_BACKUPS < <(ls -dt "${INSTALL_DIR}".backup.* 2>/dev/null || true)
if [[ ${#OLD_BACKUPS[@]} -gt 3 ]]; then
  for old in "${OLD_BACKUPS[@]:3}"; do
    rm -rf -- "$old"
    echo "  Pruned old backup: $old"
  done
fi

echo "[2/6] Obtaining application source..."
TMPDIR=$(mktemp -d)
trap 'rm -rf "$TMPDIR"' EXIT
# Deploy from a local checkout instead of GitHub (builds + deploys together,
# same as deploy/deploy.sh). Example:
#   sudo SYSTEMHELM_SRC_DIR=/path/to/systemhelm bash deploy/upgrade.sh
if [[ -n "${SYSTEMHELM_SRC_DIR:-}" ]]; then
  echo "  Using local source: $SYSTEMHELM_SRC_DIR"
  WORK_DIR="$(cd "$SYSTEMHELM_SRC_DIR" && pwd)"
  cd "$WORK_DIR"
else
  echo "  Downloading latest source from GitHub ($BRANCH branch)..."
  cd "$TMPDIR"
  curl -fsSL "$REPO_URL/archive/refs/heads/$BRANCH.tar.gz" -o systemhelm.tar.gz
  [[ -s systemhelm.tar.gz ]] || { echo "Error: download failed or empty file"; exit 1; }
  tar -tzf systemhelm.tar.gz >/dev/null || { echo "Error: downloaded archive failed integrity check"; exit 1; }
  tar -xzf systemhelm.tar.gz
  cd "systemhelm-$BRANCH"
  WORK_DIR="$(pwd)"
  echo "  Source downloaded"
fi

echo "[3/6] Building frontend..."
if ! command -v npm &>/dev/null; then
  echo "  Installing npm..."
  DEBIAN_FRONTEND=noninteractive apt-get update -qq || true
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq npm nodejs
fi
cd "$WORK_DIR/frontend"
if [[ -f package-lock.json ]]; then
  npm ci --include=dev --silent 2>/dev/null || BUILD_FAILED=1
else
  npm install --include=dev --silent 2>/dev/null || BUILD_FAILED=1
fi
if [[ "${BUILD_FAILED:-0}" -eq 0 ]]; then
  npm run build --silent 2>/dev/null || BUILD_FAILED=1
fi
cd "$WORK_DIR"
if [[ "${BUILD_FAILED:-0}" -ne 0 || ! -f backend/app/static/index.html ]]; then
  echo "  Error: Frontend build failed — aborting upgrade (installation untouched)."
  echo "  Backup (unchanged system): $BACKUP_DIR"
  echo "  To rollback (if needed):"
  echo "    systemctl stop $SERVICE_NAME"
  echo "    rm -rf $INSTALL_DIR && mv $BACKUP_DIR $INSTALL_DIR"
  echo "    systemctl start $SERVICE_NAME"
  exit 1
fi
# Audit npm dependencies
if command -v npm &>/dev/null; then
    echo "  Auditing npm dependencies..."
    cd frontend && npm audit --omit=dev 2>/dev/null || echo "  Warning: npm audit found issues"
    cd ..
fi
echo "  Frontend ready"

echo "[4/6] Updating application files..."
rm -rf "$INSTALL_DIR/backend"
cp -r backend "$INSTALL_DIR/"
cp pyproject.toml "$INSTALL_DIR/"
[[ -f requirements.prod.lock ]] && cp requirements.prod.lock "$INSTALL_DIR/"
# .env is NOT touched — preserved from current install
echo "  Application files updated"
# Record source version provenance atomically (works for both git checkouts and GitHub tarballs).
TAG="$(cd "$WORK_DIR" && git describe --tags --always 2>/dev/null)" || TAG=""
if [[ -z "$TAG" ]]; then
  TAG="$(python3 -c 'import re, pathlib, sys; m = re.search(r"version\s*=\s*\"([^\"]+)\"", pathlib.Path(sys.argv[1]).read_text()); print(m.group(1) if m else "1.0.0")' "$WORK_DIR/pyproject.toml" 2>/dev/null || echo "1.0.0")"
fi
printf '%s' "$TAG" > "$INSTALL_DIR/.version.tmp" && mv "$INSTALL_DIR/.version.tmp" "$INSTALL_DIR/.version"
echo "  Version: $TAG"

echo "[5/6] Updating Python dependencies..."
if [[ -d "$INSTALL_DIR/.venv" ]]; then
  # `-m pip`, not `.venv/bin/pip`: a copied-in venv keeps the console script's
  # original shebang, so that one silently installs into the other environment.
  "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet "$INSTALL_DIR" --no-deps
  if [[ -f "$INSTALL_DIR/requirements.prod.lock" ]]; then
    "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet -r "$INSTALL_DIR/requirements.prod.lock"
  else
    "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet "$INSTALL_DIR[dev]"
  fi
  echo "  Dependencies updated"

  # Packages already satisfied in a copied venv are skipped by pip, so its
  # bin/gunicorn keeps the stale shebang and systemd would start the wrong
  # interpreter. Abort before the restart step rather than into a broken boot.
  if [[ -x "$INSTALL_DIR/.venv/bin/gunicorn" ]]; then
    head -1 "$INSTALL_DIR/.venv/bin/gunicorn" | grep -qF "#!$INSTALL_DIR/.venv/bin/python" || {
      echo "  ERROR: $INSTALL_DIR/.venv/bin/gunicorn points outside the install dir."
      echo "  Fix: rm -rf $INSTALL_DIR/.venv && python3 -m venv $INSTALL_DIR/.venv && $INSTALL_DIR/.venv/bin/python -m pip install -r $INSTALL_DIR/requirements.prod.lock"
      exit 1
    }
  fi

  # Audit Python dependencies
  if "$INSTALL_DIR/.venv/bin/python" -c "import pip_audit" 2>/dev/null; then
      echo "  Auditing Python dependencies..."
      "$INSTALL_DIR/.venv/bin/python" -m pip_audit 2>/dev/null || echo "  Warning: pip-audit found issues"
  fi
else
  echo "  Warning: No virtual environment at $INSTALL_DIR/.venv"
fi

cp deploy/upgrade.sh "$INSTALL_DIR/"
[[ -f deploy/uninstall.sh ]] && cp deploy/uninstall.sh "$INSTALL_DIR/"
chmod +x "$INSTALL_DIR/upgrade.sh" "$INSTALL_DIR/uninstall.sh"

echo "[6/6] Restarting service..."
if [[ -f deploy/${SERVICE_NAME}.service ]]; then
  cp "deploy/${SERVICE_NAME}.service" /etc/systemd/system/
  systemctl daemon-reload
fi
systemctl restart "$SERVICE_NAME"
READY=0
for _ in $(seq 1 20); do
  if systemctl is-active --quiet "$SERVICE_NAME" \
     && curl -sf --max-time 3 "http://127.0.0.1:5252/api/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 2
done

if [[ "$READY" == "1" ]]; then
  echo ""
  echo "=== Upgrade Complete ==="
  echo "  Installation: $INSTALL_DIR"
  echo "  Backup:       $BACKUP_DIR"
  echo ""
  echo "  To rollback:"
  echo "    systemctl stop $SERVICE_NAME"
  echo "    rm -rf $INSTALL_DIR && mv $BACKUP_DIR $INSTALL_DIR"
  echo "    systemctl start $SERVICE_NAME"
else
  echo ""
  echo "=== Upgrade Failed — Rolling Back ==="
  rm -rf "$INSTALL_DIR"
  cp -a "$BACKUP_DIR" "$INSTALL_DIR"
  systemctl restart "$SERVICE_NAME" || true
  echo "Rolled back to $BACKUP_DIR. Check logs: journalctl -u $SERVICE_NAME -n 50"
  exit 1
fi