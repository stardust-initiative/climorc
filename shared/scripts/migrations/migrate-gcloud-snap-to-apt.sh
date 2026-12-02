#!/usr/bin/env bash
# Migrate gcloud CLI from snap to apt for IAP tunnel performance.
#
# The snap-installed gcloud bundles its own Python and ignores
# CLOUDSDK_PYTHON_SITEPACKAGES, so NumPy can't be loaded. This makes
# IAP TCP forwarding (used by `climorc gcp ws ssh`, VS Code remote,
# scp, etc.) significantly slower than it needs to be.
#
# The apt-installed gcloud respects CLOUDSDK_PYTHON_SITEPACKAGES=1,
# which lets it pick up the system python3-numpy package and use
# optimized upload bandwidth in IAP tunnels.
#
# Usage:  sudo bash scripts/migrate-gcloud-snap-to-apt.sh
# After:  gcloud auth login && gcloud auth application-default login

set -euo pipefail

# --------------------------------------------------------------------------
# Pre-flight checks
# --------------------------------------------------------------------------
if [[ $EUID -ne 0 ]]; then
    echo "ERROR: This script must be run as root (sudo)." >&2
    exit 1
fi

REAL_USER="${SUDO_USER:-$USER}"
REAL_HOME=$(eval echo "~$REAL_USER")

echo "==> Migrating gcloud CLI from snap to apt for user '$REAL_USER'"

# --------------------------------------------------------------------------
# Step 1: Remove snap gcloud
# --------------------------------------------------------------------------
if snap list google-cloud-cli &>/dev/null; then
    echo "==> Removing snap google-cloud-cli..."
    snap remove google-cloud-cli
else
    echo "==> snap google-cloud-cli not installed, skipping removal."
fi

# --------------------------------------------------------------------------
# Step 2: Install gcloud via apt
# --------------------------------------------------------------------------
echo "==> Adding Google Cloud apt repository..."
curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg \
    | gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg

echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
    > /etc/apt/sources.list.d/google-cloud-sdk.list

echo "==> Installing google-cloud-cli via apt..."
apt-get update -qq
apt-get install -y google-cloud-cli

# --------------------------------------------------------------------------
# Step 3: Ensure python3-numpy is installed (needed for IAP performance)
# --------------------------------------------------------------------------
if ! dpkg -s python3-numpy &>/dev/null; then
    echo "==> Installing python3-numpy..."
    apt-get install -y python3-numpy
else
    echo "==> python3-numpy already installed."
fi

# --------------------------------------------------------------------------
# Step 4: Add CLOUDSDK_PYTHON_SITEPACKAGES to bashrc
# --------------------------------------------------------------------------
BASHRC="$REAL_HOME/.bashrc"
if ! grep -q 'CLOUDSDK_PYTHON_SITEPACKAGES' "$BASHRC" 2>/dev/null; then
    echo "==> Adding CLOUDSDK_PYTHON_SITEPACKAGES=1 to $BASHRC"
    cat >> "$BASHRC" <<'BASHRC_EOF'

# Enable system site-packages for gcloud (needed for NumPy / IAP performance)
export CLOUDSDK_PYTHON_SITEPACKAGES=1
BASHRC_EOF
else
    echo "==> CLOUDSDK_PYTHON_SITEPACKAGES already in $BASHRC, skipping."
fi

# --------------------------------------------------------------------------
# Step 5: Set project default
# --------------------------------------------------------------------------
if [ -n "${CLIMORC_GCP_PROJECT:-}" ]; then
    echo "==> Setting default project to ${CLIMORC_GCP_PROJECT}..."
    su - "$REAL_USER" -c "gcloud config set project ${CLIMORC_GCP_PROJECT}" 2>/dev/null || true
else
    echo "==> CLIMORC_GCP_PROJECT unset; skipping default-project config (set it with 'gcloud config set project ...')."
fi

# --------------------------------------------------------------------------
# Done
# --------------------------------------------------------------------------
echo ""
echo "==> Migration complete!"
echo ""
echo "Next steps (run as your normal user, NOT sudo):"
echo "  1. source ~/.bashrc"
echo "  2. gcloud auth login"
echo "  3. gcloud auth application-default login"
echo ""
echo "Verification:"
echo "  which gcloud                    # Should be /usr/bin/gcloud"
echo "  gcloud version                  # Should work"
echo "  python3 -c 'import numpy'       # Should succeed"
echo "  climorc gcp ws ssh               # Should not show NumPy warning"
