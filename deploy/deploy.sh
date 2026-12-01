#!/bin/bash
#
# SystemHelm deployer — builds and deploys everything together from this checkout.
#
# One command, always in this order:
#   1. build the frontend (tsc + vite) from frontend/
#   2. reinstall Python deps ONLY if pyproject.toml/requirements.prod.lock changed
#   3. sync backend/ (including the freshly built backend/app/static/) to the install dir
#   4. restart the systemd service and verify health + served bundle
#
# This exists so a source fix can never again be "done" while the running
# service still serves a stale bundle: build and deploy are a single step.
#
# Usage:
#   sudo bash deploy/deploy.sh [--help]
#
# Environment overrides:
#   SYSTEMHELM_INSTALL_DIR  install location (default: /opt/systemhelm)
#   SYSTEMHELM_SERVICE      systemd service name (default: systemhelm)
#   SYSTEMHELM_PORT         health-check port (default: 5252)
#
# Safety:
#   - Never touches $INSTALL_DIR/.env (secrets and site config are preserved).
#   - Takes a timestamped backup of backend/ before replacing it.
#   - On failed health/bundle verification it automatically rolls back and restarts.
#
set -Eeuo pipefail

SERVICE_NAME="${SYSTEMHELM_SERVICE:-systemhelm}"
INSTALL_DIR="${SYSTEMHELM_INSTALL_DIR:-/opt/systemhelm}"
PORT="${SYSTEMHELM_PORT:-5252}"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"

BUILD_LOG=""
cleanup() {
    if [[ -n "$BUILD_LOG" && -f "$BUILD_LOG" ]]; then
        rm -f -- "$BUILD_LOG"
    fi
}
trap cleanup EXIT

log()  { printf '  %s\n' "$*"; }
step() { printf '[%s] %s\n' "$1" "$2"; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
    sed -n '2,/^set -Eeuo pipefail$/p' "${BASH_SOURCE[0]}" | sed 's/^# \?//; /^set -Eeuo pipefail$/d'
    exit 0
}

[[ "${1:-}" == "-h" || "${1:-}" == "--help" ]] && usage
[[ $# -eq 0 ]] || fail "unknown arguments: $*. See --help."

[[ $EUID -eq 0 ]] || fail "run as root (sudo)"
[[ -f "$SCRIPT_DIR/frontend/package.json" && -f "$SCRIPT_DIR/backend/app/main.py" && -f "$SCRIPT_DIR/pyproject.toml" ]] \
    || fail "not a SystemHelm checkout: $SCRIPT_DIR"
[[ -d "$INSTALL_DIR/backend" && -f "$INSTALL_DIR/.env" ]] \
    || fail "no installation at $INSTALL_DIR (run deploy/setup.sh first)"
[[ -d "$INSTALL_DIR/.venv" ]] \
    || fail "no virtualenv at $INSTALL_DIR/.venv (run deploy/setup.sh first)"
command -v systemctl >/dev/null || fail "systemctl not found"
systemctl cat "$SERVICE_NAME" >/dev/null 2>&1 \
    || fail "systemd unit '$SERVICE_NAME' not found (run deploy/setup.sh first)"
command -v curl >/dev/null || fail "curl not found (apt-get install curl)"

echo "=== SystemHelm Deployer ==="
log "Source:  $SCRIPT_DIR"
log "Target:  $INSTALL_DIR"
log "Service: $SERVICE_NAME"

step "1/5" "Backing up current backend..."
BACKUP_DIR="${INSTALL_DIR}.deploy-backup.$(date +%Y%m%d_%H%M%S)"
mkdir -p -- "$BACKUP_DIR" || fail "backup dir creation failed"
cp -a "$INSTALL_DIR/backend" "$BACKUP_DIR/" || fail "backup failed"
log "Backup: $BACKUP_DIR/backend"
# Prune old deploy backups, keeping the newest 3 (by timestamp sort).
mapfile -t OLD_BACKUPS < <(ls -dt "${INSTALL_DIR}".deploy-backup.* 2>/dev/null || true)
if [[ ${#OLD_BACKUPS[@]} -gt 3 ]]; then
    for old in "${OLD_BACKUPS[@]:3}"; do
        rm -rf -- "$old"
        log "Pruned old backup: $old"
    done
fi

rollback() {
    printf 'ERROR: %s\n' "$1" >&2
    printf 'Rolling back to %s ...\n' "$BACKUP_DIR/backend" >&2
    rm -rf -- "$INSTALL_DIR/backend"
    cp -a "$BACKUP_DIR/backend" "$INSTALL_DIR/backend"
    systemctl restart "$SERVICE_NAME" || true
    sleep 3
    if systemctl is-active --quiet "$SERVICE_NAME"; then
        echo "Rolled back; service is active again." >&2
    else
        echo "Rollback restart failed — inspect: journalctl -u $SERVICE_NAME -n 50" >&2
    fi
    exit 1
}

step "2/5" "Building frontend..."
if ! command -v npm >/dev/null; then
    log "Installing npm..."
    apt-get update -qq || true
    apt-get install -y -qq npm nodejs || fail "could not install npm"
fi
BUILD_LOG="$(mktemp)" || fail "could not create build log"
# --include=dev: the build toolchain (tsc, vite, vitest) lives in
# devDependencies, which npm would otherwise omit when NODE_ENV=production.
if [[ -f "$SCRIPT_DIR/frontend/package-lock.json" ]]; then
    (cd "$SCRIPT_DIR/frontend" && npm ci --include=dev --silent >"$BUILD_LOG" 2>&1) \
        || { tail -n 20 "$BUILD_LOG" >&2; fail "npm ci failed (see above)"; }
else
    (cd "$SCRIPT_DIR/frontend" && npm install --include=dev --silent >"$BUILD_LOG" 2>&1) \
        || { tail -n 20 "$BUILD_LOG" >&2; fail "npm install failed (see above)"; }
fi
(cd "$SCRIPT_DIR/frontend" && npm run build >"$BUILD_LOG" 2>&1) \
    || { tail -n 30 "$BUILD_LOG" >&2; fail "frontend build failed (see above)"; }
[[ -f "$SCRIPT_DIR/backend/app/static/index.html" ]] \
    || fail "build produced no backend/app/static/index.html"
BUILT_BUNDLE="$(basename "$(ls "$SCRIPT_DIR"/backend/app/static/assets/index-*.js 2>/dev/null | head -n 1)")"
[[ -n "$BUILT_BUNDLE" ]] || fail "build produced no JS bundle"
log "Built bundle: $BUILT_BUNDLE"

step "3/5" "Syncing Python dependencies (only if changed)..."
PY_CHANGED=0
for f in pyproject.toml requirements.prod.lock; do
    if [[ -f "$SCRIPT_DIR/$f" ]]; then
        if [[ ! -f "$INSTALL_DIR/$f" ]] || ! cmp -s "$SCRIPT_DIR/$f" "$INSTALL_DIR/$f"; then
            PY_CHANGED=1
        fi
    fi
done
if [[ "$PY_CHANGED" == "1" ]]; then
    log "Dependency manifests changed — reinstalling."
    cp "$SCRIPT_DIR/pyproject.toml" "$INSTALL_DIR/"
    [[ -f "$SCRIPT_DIR/requirements.prod.lock" ]] && cp "$SCRIPT_DIR/requirements.prod.lock" "$INSTALL_DIR/"
    # Invoke pip as `-m pip`, never `.venv/bin/pip`: that console script's shebang
    # is baked in at venv-creation time, so in a moved/copied venv it runs a
    # different interpreter and silently installs somewhere else.
    "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet "$INSTALL_DIR" --no-deps \
        || fail "pip install failed"
    if [[ -f "$INSTALL_DIR/requirements.prod.lock" ]]; then
        "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet -r "$INSTALL_DIR/requirements.prod.lock" \
            || fail "pip install -r requirements.prod.lock failed"
    else
        "$INSTALL_DIR/.venv/bin/python" -m pip install --quiet "$INSTALL_DIR[dev]" \
            || fail "pip install failed"
    fi
else
    log "Dependency manifests unchanged — skipping pip."
fi

step "4/5" "Syncing backend (with freshly built frontend)..."
rm -rf -- "$INSTALL_DIR/backend"
cp -r "$SCRIPT_DIR/backend" "$INSTALL_DIR/" || rollback "backend sync failed"
[[ -f "$INSTALL_DIR/backend/app/static/index.html" ]] || rollback "static/ missing after sync"
# Keep management scripts alongside the install, like upgrade.sh does.
cp "$SCRIPT_DIR/deploy/upgrade.sh" "$INSTALL_DIR/" 2>/dev/null || true
[[ -f "$SCRIPT_DIR/deploy/uninstall.sh" ]] && cp "$SCRIPT_DIR/deploy/uninstall.sh" "$INSTALL_DIR/" || true
[[ -f "$SCRIPT_DIR/deploy/deploy.sh" ]] && cp "$SCRIPT_DIR/deploy/deploy.sh" "$INSTALL_DIR/" || true
chmod +x "$INSTALL_DIR"/upgrade.sh "$INSTALL_DIR"/uninstall.sh "$INSTALL_DIR"/deploy.sh 2>/dev/null || true
log ".env untouched (secrets preserved)"
# Record source version provenance atomically.
TAG="$(cd "$SCRIPT_DIR" && git describe --tags --always 2>/dev/null)" || TAG=""
[[ -n "$TAG" ]] || TAG="0.1.0"
printf '%s' "$TAG" > "$INSTALL_DIR/.version.tmp" && mv "$INSTALL_DIR/.version.tmp" "$INSTALL_DIR/.version"
log "Version: $TAG"

step "5/5" "Restarting service and verifying..."
# systemd's ExecStart runs .venv/bin/gunicorn, whose shebang is frozen at
# venv-creation time. A venv copied in from another path would restart with the
# wrong interpreter and serve an environment missing these deps. Abort before
# restarting so the currently running service keeps serving while it is fixed.
if [[ -x "$INSTALL_DIR/.venv/bin/gunicorn" ]]; then
    head -1 "$INSTALL_DIR/.venv/bin/gunicorn" | grep -qF "#!$INSTALL_DIR/.venv/bin/python" \
        || fail ".venv/bin/gunicorn shebang points outside $INSTALL_DIR — recreate the venv: python3 -m venv $INSTALL_DIR/.venv && $INSTALL_DIR/.venv/bin/python -m pip install -r $INSTALL_DIR/requirements.prod.lock, then re-run this deploy"
fi
systemctl restart "$SERVICE_NAME" || rollback "service restart failed"
READY=0
for _ in $(seq 1 30); do
    if systemctl is-active --quiet "$SERVICE_NAME" \
        && curl -sf --max-time 3 "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
        READY=1
        break
    fi
    sleep 2
done
[[ "$READY" == "1" ]] || rollback "service did not become healthy (journalctl -u $SERVICE_NAME -n 50)"
SERVED_BUNDLE="$(curl -sf --max-time 5 "http://127.0.0.1:${PORT}/login" \
    | grep -o 'index-[A-Za-z0-9_-]*\.js' | head -n 1 || true)"
[[ "$SERVED_BUNDLE" == "$BUILT_BUNDLE" ]] \
    || rollback "served bundle ($SERVED_BUNDLE) != built bundle ($BUILT_BUNDLE)"
log "Health: ok — serving $SERVED_BUNDLE"

echo ""
echo "=== Deploy Complete ==="
echo "  Bundle:  $SERVED_BUNDLE"
echo "  Backup:  $BACKUP_DIR/backend"
echo "  Logs:    journalctl -u $SERVICE_NAME -f"
echo ""
echo "  To roll back:"
echo "    systemctl stop $SERVICE_NAME"
echo "    rm -rf $INSTALL_DIR/backend && cp -a $BACKUP_DIR/backend $INSTALL_DIR/backend"
echo "    systemctl start $SERVICE_NAME"
