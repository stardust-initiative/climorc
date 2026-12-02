#!/bin/bash
# =============================================================================
# GCS Fuse Installation Script
# =============================================================================
# Installs and configures gcsfuse for mounting GCS buckets.
#
# Usage: sudo ./install_gcsfuse.sh
# =============================================================================

set -euo pipefail

echo "================================================"
echo "Installing gcsfuse for GCS Bucket Mounting"
echo "================================================"

# -----------------------------------------------------------------------------
# Install gcsfuse
# -----------------------------------------------------------------------------

echo "Installing gcsfuse from GitHub releases..."

# Install fuse dependency
dnf install -y fuse

# Install gcsfuse from the latest RPM on GitHub
GCSFUSE_VERSION="2.7.0"
GCSFUSE_RPM="gcsfuse-${GCSFUSE_VERSION}-1.x86_64.rpm"
GCSFUSE_URL="https://github.com/GoogleCloudPlatform/gcsfuse/releases/download/v${GCSFUSE_VERSION}/${GCSFUSE_RPM}"

echo "Downloading gcsfuse ${GCSFUSE_VERSION}..."
curl -L -o "/tmp/${GCSFUSE_RPM}" "${GCSFUSE_URL}"
dnf install -y "/tmp/${GCSFUSE_RPM}"
rm -f "/tmp/${GCSFUSE_RPM}"

echo "gcsfuse installed"

# -----------------------------------------------------------------------------
# Configure gcsfuse
# -----------------------------------------------------------------------------

echo "Configuring gcsfuse..."

# Create gcsfuse configuration directory
mkdir -p /etc/gcsfuse

# Create default configuration for CESM data buckets
cat > /etc/gcsfuse/cesm-data.yaml << 'EOF'
# gcsfuse configuration for CESM data bucket
file-mode: "0644"
dir-mode: "0755"
implicit-dirs: true
metadata-cache:
  stat-cache-max-size-mb: 512
  type-cache-max-size-mb: 64
  ttl-secs: 60
file-cache:
  max-size-mb: 10240
  cache-file-for-range-read: true
EOF

# Create mount point for CESM input data (alternative to shared storage for input)
mkdir -p /mnt/gcs-cesm-data

echo "gcsfuse configured"

# -----------------------------------------------------------------------------
# Create Helper Scripts
# -----------------------------------------------------------------------------

echo "Creating GCS helper scripts..."

# Create mount script
cat > /usr/local/bin/mount-gcs-cesm << 'EOF'
#!/bin/bash
# Mount CESM GCS bucket
# Usage: mount-gcs-cesm [bucket-name]

BUCKET="${1:-${CESM_GCS_BUCKET:-}}"
MOUNT_POINT="/mnt/gcs-cesm-data"

if [ -z "$BUCKET" ]; then
    echo "usage: mount-gcs-cesm <bucket-name>   (or set CESM_GCS_BUCKET)" >&2
    exit 1
fi

# Check if already mounted
if mountpoint -q "$MOUNT_POINT"; then
    echo "GCS bucket already mounted at $MOUNT_POINT"
    exit 0
fi

echo "Mounting gs://$BUCKET to $MOUNT_POINT..."
gcsfuse --config-file=/etc/gcsfuse/cesm-data.yaml "$BUCKET" "$MOUNT_POINT"

echo "Mounted gs://$BUCKET at $MOUNT_POINT"
EOF

chmod +x /usr/local/bin/mount-gcs-cesm

# Create unmount script
cat > /usr/local/bin/umount-gcs-cesm << 'EOF'
#!/bin/bash
# Unmount CESM GCS bucket
MOUNT_POINT="/mnt/gcs-cesm-data"

if mountpoint -q "$MOUNT_POINT"; then
    echo "Unmounting $MOUNT_POINT..."
    fusermount -u "$MOUNT_POINT"
    echo "Unmounted"
else
    echo "$MOUNT_POINT is not mounted"
fi
EOF

chmod +x /usr/local/bin/umount-gcs-cesm

echo "GCS helper scripts created"

# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------

echo ""
echo "================================================"
echo "gcsfuse Installation Complete"
echo "================================================"
echo ""
echo "Commands available:"
echo "  mount-gcs-cesm [bucket]  - Mount CESM GCS bucket"
echo "  umount-gcs-cesm          - Unmount CESM GCS bucket"
echo ""
echo "Note: Shared storage (/shared) is the primary storage for CESM."
echo "      GCS via gcsfuse is for input data syncing only."
echo ""
