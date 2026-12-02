#!/bin/bash
# =============================================================================
# Snapshot Stock CAM Source Tree
# =============================================================================
# Resets the shared CAM source tree to its stock (git-clean) state and creates
# a tarball snapshot. This snapshot can later be used to restore CAM to a known
# clean state before applying mods, preventing leftover files from a previous
# mods repo from contaminating the build.
#
# The snapshot is saved to /shared/cesm/cam-stock-snapshot.tar.gz
#
# Safety:
#   - Resets CAM via git before snapshotting (never captures dirty state)
#   - Writes to a temp file first, then atomically renames (no partial tarballs)
#   - Stores a checksum alongside the snapshot for integrity verification
#   - Backs up the previous snapshot before overwriting
#
# Prerequisites:
#   - Must be run on the cluster controller (GCP) or head node (AWS)
#   - /shared/cesm/CESM2.1.5 must exist with a valid git checkout
#
# Usage: sudo snapshot-cam
# =============================================================================

set -e

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: This script must be run as root (sudo snapshot-cam)" >&2
    exit 1
fi

# SSM sessions may not set HOME, which breaks git config --global
export HOME="${HOME:-/root}"

CESM_DATA_ROOT="${CESM_DATA_ROOT:-/shared/cesm}"
CAM_DIR="${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5/components/cam"
SNAPSHOT_PATH="${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz"
SNAPSHOT_CHECKSUM="${SNAPSHOT_PATH}.sha256"
SNAPSHOT_TMP="${SNAPSHOT_PATH}.tmp.$$"

if [ ! -d "$CAM_DIR/.git" ]; then
    echo "ERROR: $CAM_DIR is not a git repository" >&2
    exit 1
fi

# Reset CAM to stock state via git
echo "Resetting CAM source tree to stock state..."
git config --global --add safe.directory "$CAM_DIR" 2>/dev/null || true
git -C "$CAM_DIR" checkout -- .
git -C "$CAM_DIR" clean -fd

# Verify clean
DIRTY=$(git -C "$CAM_DIR" status --porcelain | wc -l)
if [ "$DIRTY" -ne 0 ]; then
    echo "ERROR: CAM tree still has $DIRTY uncommitted changes after reset." >&2
    echo "  This should not happen. Check the git state manually." >&2
    git -C "$CAM_DIR" status --short >&2
    exit 1
fi

echo "CAM reset to stock (commit: $(git -C "$CAM_DIR" log --oneline -1))"

# Create snapshot atomically: write to temp, then rename
echo "Creating snapshot..."
tar czf "$SNAPSHOT_TMP" -C "${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5/components" cam/

# Verify the temp tarball is valid
if ! tar tzf "$SNAPSHOT_TMP" > /dev/null 2>&1; then
    echo "ERROR: Snapshot tarball is corrupt. Aborting." >&2
    rm -f "$SNAPSHOT_TMP"
    exit 1
fi

# Back up previous snapshot if it exists
if [ -f "$SNAPSHOT_PATH" ]; then
    mv "$SNAPSHOT_PATH" "${SNAPSHOT_PATH}.bak"
    rm -f "$SNAPSHOT_CHECKSUM"
    echo "  Previous snapshot backed up to ${SNAPSHOT_PATH}.bak"
fi

# Atomic rename
mv "$SNAPSHOT_TMP" "$SNAPSHOT_PATH"

# Store checksum for integrity verification during restore
sha256sum "$SNAPSHOT_PATH" > "$SNAPSHOT_CHECKSUM"

SNAPSHOT_SIZE=$(du -h "$SNAPSHOT_PATH" | cut -f1)
echo "Snapshot saved to $SNAPSHOT_PATH ($SNAPSHOT_SIZE)"
echo "Checksum saved to $SNAPSHOT_CHECKSUM"
