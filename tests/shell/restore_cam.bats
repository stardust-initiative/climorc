#!/usr/bin/env bats

# Tests for shared/scripts/restore_cam.sh — the script that restores the shared
# CAM tree to stock from the snapshot created by snapshot-cam. It is the
# CAM-restore step of apply-cesm-mods on its own (no mods clone, no overlays),
# used to build pure unmodified CESM.
#
# tar/sha256sum run for real against a tiny fixture; no external mocks needed.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/restore_cam.sh"

    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"

    # The components dir the snapshot restores into, and a CAM tree to snapshot.
    COMPONENTS_DIR="${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5/components"
    CAM_DIR="${COMPONENTS_DIR}/cam"
    mkdir -p "${CAM_DIR}/src"

    SNAPSHOT_PATH="${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz"
    SNAPSHOT_CHECKSUM="${SNAPSHOT_PATH}.sha256"
}

# Build a valid snapshot (+checksum) capturing the given file content as the
# stock version of cam/src/stock.F90.
make_snapshot() {
    local content="$1"
    echo "${content}" > "${CAM_DIR}/src/stock.F90"
    tar czf "${SNAPSHOT_PATH}" -C "${COMPONENTS_DIR}" cam/
    sha256sum "${SNAPSHOT_PATH}" > "${SNAPSHOT_CHECKSUM}"
}

@test "restore_cam: parses (bash -n)" {
    run bash -n "${SCRIPT}"
    assert_success
}

@test "restore_cam: --help prints usage and exits 0" {
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "Usage: restore-cam"
}

@test "restore_cam: rejects unknown options" {
    run bash "${SCRIPT}" --bogus
    assert_failure
    assert_output --partial "Unknown option"
}

@test "restore_cam: errors (no prompt) when snapshot is missing" {
    run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "CAM snapshot not found"
    assert_output --partial "sudo snapshot-cam"
}

@test "restore_cam: restores stock content over a modified tree" {
    make_snapshot "stock source"
    # Simulate a mod having overwritten the shared CAM file.
    echo "modified by apply-cesm-mods" > "${CAM_DIR}/src/stock.F90"

    run bash "${SCRIPT}"
    assert_success
    assert_output --partial "CAM restored to stock state"
    run cat "${CAM_DIR}/src/stock.F90"
    assert_output "stock source"
}

@test "restore_cam: works when no checksum file is present" {
    make_snapshot "stock source"
    rm -f "${SNAPSHOT_CHECKSUM}"
    echo "dirty" > "${CAM_DIR}/src/stock.F90"

    run bash "${SCRIPT}"
    assert_success
    run cat "${CAM_DIR}/src/stock.F90"
    assert_output "stock source"
}

@test "restore_cam: aborts on checksum mismatch without touching the tree" {
    make_snapshot "stock source"
    # Corrupt the snapshot after the checksum was recorded.
    echo "corrupt" >> "${SNAPSHOT_PATH}"
    echo "modified" > "${CAM_DIR}/src/stock.F90"

    run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "checksum mismatch"
    # Tree must be left untouched (not restored) on a checksum failure.
    run cat "${CAM_DIR}/src/stock.F90"
    assert_output "modified"
}
