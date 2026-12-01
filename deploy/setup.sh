#!/bin/bash
set -euo pipefail

INSTALL_DIR="/opt/systemhelm"
SERVICE_USER="systemhelm"
SERVICE_NAME="systemhelm"
PAM_FILE="/etc/pam.d/${SERVICE_NAME}"
LOGROTATE_FILE="/etc/logrotate.d/${SERVICE_NAME}"

echo "=== SystemHelm Installer ==="

if [[ $EUID -ne 0 ]]; then
  echo "Error: This script must be run as root (sudo)"
  exit 1
fi

# Detect source directory — works whether run from cloned repo or from
# install.sh after tarball extraction (SCRIPT_DIR = project root)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "[1/9] Checking and installing dependencies..."

DEPS_TO_INSTALL=""

if ! command -v python3 &>/dev/null; then
  DEPS_TO_INSTALL="$DEPS_TO_INSTALL python3"
fi

if command -v python3 &>/dev/null && ! python3 -c 'import venv' &>/dev/null; then
  DEPS_TO_INSTALL="$DEPS_TO_INSTALL python3-venv"
fi

if ! command -v npm &>/dev/null; then
  DEPS_TO_INSTALL="$DEPS_TO_INSTALL npm nodejs"
fi

if ! command -v curl &>/dev/null; then
  DEPS_TO_INSTALL="$DEPS_TO_INSTALL curl"
fi

if [[ -n "$DEPS_TO_INSTALL" ]]; then
  echo "  Installing: $DEPS_TO_INSTALL"
  DEBIAN_FRONTEND=noninteractive apt-get update -qq || true
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $DEPS_TO_INSTALL
fi

PY_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_MAJOR=$(echo "$PY_VERSION" | cut -d. -f1)
PY_MINOR=$(echo "$PY_VERSION" | cut -d. -f2)
if [[ $PY_MAJOR -lt 3 ]] || [[ $PY_MAJOR -eq 3 && $PY_MINOR -lt 10 ]]; then
  echo "Error: Python 3.10+ required (found $PY_VERSION)"
  exit 1
fi
echo "  Python $PY_VERSION — OK"

echo "[2/9] Creating system user..."
if ! id "$SERVICE_USER" &>/dev/null; then
  useradd --system --no-create-home --shell /usr/sbin/nologin "$SERVICE_USER"
  echo "  User '$SERVICE_USER' created"
else
  echo "  User '$SERVICE_USER' already exists"
fi

echo "[3/9] Creating install directory..."
mkdir -p "$INSTALL_DIR"

echo "[4/9] Building frontend..."
cd "$SCRIPT_DIR/frontend"
if [[ -f package-lock.json ]]; then
  npm ci --include=dev --silent
else
  npm install --include=dev --silent
fi
npm run build --silent
cd "$SCRIPT_DIR"

# Audit npm dependencies
if command -v npm &>/dev/null; then
    echo "  Auditing npm dependencies..."
    cd frontend && npm audit --omit=dev 2>/dev/null || echo "  Warning: npm audit found issues"
    cd "$SCRIPT_DIR"
fi

if [[ ! -f backend/app/static/index.html ]]; then
  echo "Error: Frontend build failed — backend/app/static/index.html not found"
  exit 1
fi
echo "  Frontend built successfully"

echo "[5/9] Copying application files to $INSTALL_DIR..."
rm -rf "$INSTALL_DIR/backend"
cp -r "$SCRIPT_DIR/backend" "$INSTALL_DIR/"
cp "$SCRIPT_DIR/pyproject.toml" "$INSTALL_DIR/"
if [[ -f "$SCRIPT_DIR/requirements.prod.lock" ]]; then
  cp "$SCRIPT_DIR/requirements.prod.lock" "$INSTALL_DIR/"
fi
TAG="$(cd "$SCRIPT_DIR" && git describe --tags --always 2>/dev/null)" || TAG=""
if [[ -z "$TAG" ]]; then
  TAG="$(python3 -c 'import re, pathlib; m = re.search(r"version\s*=\s*\"([^\"]+)\"", pathlib.Path("pyproject.toml").read_text()); print(m.group(1) if m else "1.0.0")' 2>/dev/null || echo "1.0.0")"
fi
printf '%s' "$TAG" > "$INSTALL_DIR/.version.tmp" && mv "$INSTALL_DIR/.version.tmp" "$INSTALL_DIR/.version"

echo "[6/9] Setting up Python virtual environment..."
python3 -m venv "$INSTALL_DIR/.venv"
# Invoke pip as `-m pip`, never `.venv/bin/pip`: that console script keeps the
# shebang written at venv-creation time, so over a copied-in venv it silently
# installs into a different environment.
"$INSTALL_DIR/.venv/bin/python" -m pip install --quiet "$INSTALL_DIR" --no-deps
if [[ -f "$INSTALL_DIR/requirements.prod.lock" ]]; then
  "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet -r "$INSTALL_DIR/requirements.prod.lock"
else
  "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet "$INSTALL_DIR[dev]"
fi
echo "  Dependencies installed"

# "python3 -m venv" over an existing directory does not rewrite its bin/ scripts,
# so a venv copied here from another path can survive the step above with a
# shebang that would start the service on the wrong interpreter.
if [[ -x "$INSTALL_DIR/.venv/bin/gunicorn" ]]; then
  head -1 "$INSTALL_DIR/.venv/bin/gunicorn" | grep -qF "#!$INSTALL_DIR/.venv/bin/python" || {
    echo "  ERROR: $INSTALL_DIR/.venv/bin/gunicorn points outside the install dir."
    echo "  Fix: rm -rf $INSTALL_DIR/.venv && python3 -m venv $INSTALL_DIR/.venv, then re-run setup.sh."
    exit 1
  }
fi

# Audit Python dependencies
if "$INSTALL_DIR/.venv/bin/python" -c "import pip_audit" 2>/dev/null; then
    echo "  Auditing Python dependencies..."
    "$INSTALL_DIR/.venv/bin/python" -m pip_audit 2>/dev/null || echo "  Warning: pip-audit found issues"
fi

echo "[7/9] Generating JWT secret and configuration..."
ENV_PREEXISTED=false
if [[ -f "$INSTALL_DIR/.env" ]]; then
  ENV_PREEXISTED=true
  cp -a "$INSTALL_DIR/.env" "$INSTALL_DIR/.env.backup.$(date +%Y%m%d_%H%M%S)"
  echo "  Existing configuration preserved at $INSTALL_DIR/.env (backup created)"
else
  JWT_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  cat > "$INSTALL_DIR/.env" <<EOF
SYSTEMHELM_JWT_SECRET=${JWT_SECRET}
SYSTEMHELM_JWT_ALGORITHM=HS256
SYSTEMHELM_ACCESS_TOKEN_MINUTES=1440
SYSTEMHELM_REFRESH_IDLE_HOURS=720
SYSTEMHELM_REFRESH_ABSOLUTE_DAYS=30
SYSTEMHELM_BROWSE_ROOT=/home
# Set to true when serving behind an HTTPS reverse proxy.
SYSTEMHELM_COOKIE_SECURE=false
# Admin users (comma-separated). Leave empty to disable admin-restricted features.
SYSTEMHELM_ADMIN_USERS=
EOF
  chmod 600 "$INSTALL_DIR/.env"
  echo "  Configuration saved to $INSTALL_DIR/.env"
fi
if [[ "$ENV_PREEXISTED" == "true" ]]; then
  echo "Existing $INSTALL_DIR/.env preserved — ensure SYSTEMHELM_ADMIN_USERS is set"
fi

echo "[8/9] Installing systemd service..."
cp "$SCRIPT_DIR/deploy/${SERVICE_NAME}.service" /etc/systemd/system/
if [[ -f "$SCRIPT_DIR/deploy/pam.d/${SERVICE_NAME}" ]]; then
  cp "$SCRIPT_DIR/deploy/pam.d/${SERVICE_NAME}" "$PAM_FILE"
  echo "  PAM config installed"
fi
if [[ -f "$SCRIPT_DIR/deploy/logrotate/${SERVICE_NAME}" ]]; then
  cp "$SCRIPT_DIR/deploy/logrotate/${SERVICE_NAME}" "$LOGROTATE_FILE"
  echo "  logrotate config installed"
fi
systemctl daemon-reload

cp "$SCRIPT_DIR/deploy/upgrade.sh" "$INSTALL_DIR/"
cp "$SCRIPT_DIR/deploy/uninstall.sh" "$INSTALL_DIR/"
chmod +x "$INSTALL_DIR/upgrade.sh" "$INSTALL_DIR/uninstall.sh"
echo "  Service and management scripts installed"

echo "[9/9] Enabling and starting service..."
systemctl enable --now "$SERVICE_NAME"
sleep 2

if systemctl is-active --quiet "$SERVICE_NAME"; then
  echo ""
  echo "=== Installation Complete ==="
  echo "  Service: systemctl status $SERVICE_NAME"
  echo "  Logs:    journalctl -u $SERVICE_NAME -f"
  echo "  Access:  http://<server-ip>:5252 (configure reverse proxy as needed)"
  echo ""
  echo "  To upgrade later: sudo bash $INSTALL_DIR/upgrade.sh"
  echo "  To uninstall:     sudo bash $INSTALL_DIR/uninstall.sh"
else
  echo ""
  echo "=== Installation Warning ==="
  echo "Service may not have started. Check logs:"
  echo "  journalctl -u $SERVICE_NAME -n 50 --no-pager"
  exit 1
fi


