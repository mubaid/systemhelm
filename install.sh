#!/bin/bash
set -euo pipefail

REPO_URL="${SYSTEMHELM_REPO_URL:-https://github.com/mubaid/systemhelm}"
BRANCH="${SYSTEMHELM_BRANCH:-main}"

echo "=== SystemHelm Quick Installer ==="

if [ "$(id -u)" -ne 0 ]; then
  echo "Error: This script must be run as root (sudo)"
  echo "Example: curl -fsSL https://raw.githubusercontent.com/mubaid/systemhelm/main/install.sh | sudo bash"
  exit 1
fi

if ! command -v curl &>/dev/null; then
  echo "Installing curl..."
  DEBIAN_FRONTEND=noninteractive apt-get update -qq || true
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl
fi

if ! command -v tar &>/dev/null; then
  echo "Installing tar..."
  DEBIAN_FRONTEND=noninteractive apt-get update -qq || true
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq tar
fi

TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

echo "Downloading latest SystemHelm from $BRANCH branch..."
cd "$TMP_DIR"
curl -fsSL "$REPO_URL/archive/refs/heads/$BRANCH.tar.gz" -o systemhelm.tar.gz
[[ -s systemhelm.tar.gz ]] || { echo "Error: download failed or empty file"; exit 1; }
tar -tzf systemhelm.tar.gz >/dev/null || { echo "Error: downloaded archive failed integrity check"; exit 1; }

echo "Extracting archive..."
tar -xzf systemhelm.tar.gz
cd systemhelm-$BRANCH

echo "Running setup script..."
chmod +x deploy/setup.sh
bash deploy/setup.sh
