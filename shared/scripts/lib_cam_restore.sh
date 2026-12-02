# shellcheck shell=bash
# =============================================================================
# CAM Snapshot Restore — shared helper (sourced, not executed)
# =============================================================================
# Defines cam_restore_from_snapshot(), the stock-CAM restore step shared by
# `restore-cam` (restore only) and `apply-cesm-mods` (restore, then overlay
# mods). CAM is a *shared* source tree, so restoring from the snapshot that
# `snapshot-cam` produced is how both get back to a known stock state.
#
# The two callers differ ONLY in how they treat a MISSING snapshot — a hard
# error for restore-cam (nothing to overlay onto), a warn-and-prompt for
# apply-cesm-mods (it can still overlay mods onto the current tree). That policy
# is left to the caller via the return code; everything else lives here.
#
# Sourced by both scripts relative to their own dir (repo: shared/scripts/;
# installed: /usr/local/bin/). Installed non-executable — it is a library.
# =============================================================================

# cam_restore_from_snapshot SNAPSHOT_PATH CHECKSUM_PATH COMPONENTS_DIR
#
# Restores the CAM tree under COMPONENTS_DIR from SNAPSHOT_PATH, verifying
# CHECKSUM_PATH first when it exists. Emits progress/errors on stdout/stderr.
#
# Return codes:
#   0  restored successfully
#   2  no snapshot at SNAPSHOT_PATH — caller decides what that means
#   1  a snapshot exists but verification or extraction failed
cam_restore_from_snapshot() {
    local snapshot_path="$1" checksum_path="$2" components_dir="$3"

    # No snapshot: the caller owns the policy (hard error vs. continue-anyway).
    [ -f "$snapshot_path" ] || return 2

    # Verify snapshot integrity if a checksum exists.
    if [ -f "$checksum_path" ]; then
        if ! (cd "$(dirname "$snapshot_path")" && sha256sum --check --quiet "$checksum_path" 2>/dev/null); then
            echo "ERROR: Snapshot checksum mismatch — file may be corrupt." >&2
            echo "  Re-create it with: sudo snapshot-cam" >&2
            return 1
        fi
    fi

    echo "Restoring CAM source tree from snapshot..."
    # --no-overwrite-dir: skip restoring metadata (mode/mtime) on existing
    # directories. Without it, tar tries to chmod/utime each directory in the
    # archive; on GCP the shared CAM dirs are root-owned (created by
    # init_cesm.sh as root), so non-root users get EPERM and tar exits 2 even
    # though file contents extract fine.
    if ! tar xzf "$snapshot_path" --no-same-owner --no-same-permissions \
        --no-overwrite-dir \
        -C "$components_dir"; then
        echo "ERROR: Failed to restore CAM from snapshot." >&2
        if [ -f "$checksum_path" ]; then
            echo "  Snapshot checksum verified above, so the tarball is intact." >&2
            echo "  This is likely a permissions or filesystem error — check the tar output above." >&2
        else
            echo "  No checksum file present; the snapshot may be corrupt." >&2
            echo "  Re-create it with: sudo snapshot-cam" >&2
        fi
        return 1
    fi

    echo "  CAM restored to stock state"
    return 0
}
