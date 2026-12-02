#!/bin/bash
# =============================================================================
# Restore Stock CAM Source Tree (Cloud-Agnostic)
# =============================================================================
# Restores the shared CAM source tree to its stock (unmodded) state from the
# snapshot created by `snapshot-cam`. This is a subset of `apply-cesm-mods`:
# it performs only the CAM-restore step, without cloning a mods repo or
# overlaying any src/cam or src/case files.
#
# Use it to run pure CESM jobs — CAM is a shared tree, so mods a previous
# `apply-cesm-mods` overlaid onto it persist across builds. Restoring stock
# CAM guarantees a subsequent ./case.build compiles unmodified CESM.
#
# Unlike `apply-cesm-mods`, this does NOT need to run from a case directory —
# it operates on the shared CAM tree only.
#
# The snapshot lives at /shared/cesm/cam-stock-snapshot.tar.gz and is created
# by `snapshot-cam` (run once by Ansible on configure). Without it there is
# nothing to restore, so this script errors out rather than guessing.
#
# Usage: restore-cam
# =============================================================================

set -e

# Both clouds mount shared storage at /shared. Overridable for tests, matching
# snapshot_cam.sh (its sibling that produces the snapshot this consumes).
CESM_DATA_ROOT="${CESM_DATA_ROOT:-/shared/cesm}"
CAM_COMPONENTS_DIR="${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5/components"
SNAPSHOT_PATH="${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz"
SNAPSHOT_CHECKSUM="${SNAPSHOT_PATH}.sha256"

# Shared verify+extract helper — the CAM-restore step apply-cesm-mods also uses
# (repo: alongside this script; installed: /usr/local/bin/). Overridable for tests.
CAM_RESTORE_LIB="${CAM_RESTORE_LIB:-$(dirname "${BASH_SOURCE[0]:-$0}")/lib_cam_restore.sh}"
# shellcheck source=lib_cam_restore.sh
# shellcheck disable=SC1090,SC1091
. "$CAM_RESTORE_LIB"

# -----------------------------------------------------------------------------
# Parse Arguments
# -----------------------------------------------------------------------------

while [[ $# -gt 0 ]]; do
    case $1 in
        -h|--help)
            echo "Usage: restore-cam"
            echo ""
            echo "Restore the shared CAM source tree to its stock (unmodded) state"
            echo "from the snapshot created by snapshot-cam."
            echo ""
            echo "This is the CAM-restore step of apply-cesm-mods on its own, with no"
            echo "mods repo clone and no overlays. Use it to build pure, unmodified"
            echo "CESM after a previous apply-cesm-mods modified the shared CAM tree."
            echo ""
            echo "Does not need to run from a case directory."
            echo ""
            echo "Options:"
            echo "  -h, --help  Show this help message"
            echo ""
            echo "If no snapshot exists yet, create one with: sudo snapshot-cam"
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            echo "Use -h or --help for usage information" >&2
            exit 1
            ;;
    esac
done

# -----------------------------------------------------------------------------
# Restore CAM
# -----------------------------------------------------------------------------

# The || rc capture keeps `set -e` from aborting on the helper's non-zero codes.
rc=0
cam_restore_from_snapshot "$SNAPSHOT_PATH" "$SNAPSHOT_CHECKSUM" "$CAM_COMPONENTS_DIR" || rc=$?

if [ "$rc" -eq 2 ]; then
    # Nothing to restore without a snapshot. (apply-cesm-mods prompts to
    # "continue anyway" here because it can still overlay mods onto the current
    # tree; a pure restore has no such fallback, so this is a hard error.)
    echo "ERROR: CAM snapshot not found at $SNAPSHOT_PATH" >&2
    echo "  There is nothing to restore. Create a stock snapshot first with:" >&2
    echo "    sudo snapshot-cam" >&2
    exit 1
elif [ "$rc" -ne 0 ]; then
    # Snapshot present but verify/extract failed — helper already explained why.
    exit 1
fi

echo ""
echo "You can now run ./case.build for a pure (unmodded) CESM build."
