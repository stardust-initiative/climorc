#!/usr/bin/env bats

# Tests for shared/scripts/lib_cam_restore.sh — the sourced helper holding the
# CAM verify+restore step shared by restore-cam and apply-cesm-mods. The
# function is exercised directly (sourced), so both callers inherit this
# coverage; the callers' own bats only need to check their missing-snapshot
# policy on top of it.
#
# tar/sha256sum run for real against a tiny fixture; no external mocks needed.

setup() {
    load helpers
    # shellcheck source=../../shared/scripts/lib_cam_restore.sh
    source "${REPO_ROOT}/shared/scripts/lib_cam_restore.sh"

    COMPONENTS_DIR="${BATS_TEST_TMPDIR}/components"
    CAM_DIR="${COMPONENTS_DIR}/cam"
    mkdir -p "${CAM_DIR}/src"

    SNAPSHOT_PATH="${BATS_TEST_TMPDIR}/cam-stock-snapshot.tar.gz"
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

restore() {
    cam_restore_from_snapshot "${SNAPSHOT_PATH}" "${SNAPSHOT_CHECKSUM}" "${COMPONENTS_DIR}"
}

@test "lib_cam_restore: library parses (bash -n)" {
    run bash -n "${REPO_ROOT}/shared/scripts/lib_cam_restore.sh"
    assert_success
}

@test "lib_cam_restore: returns 2 (not an error) when the snapshot is missing" {
    run restore
    [ "$status" -eq 2 ]
    # No snapshot means no output — the caller owns the messaging/policy.
    assert_output ""
}

@test "lib_cam_restore: restores stock content over a modified tree, returns 0" {
    make_snapshot "stock source"
    echo "modified by apply-cesm-mods" > "${CAM_DIR}/src/stock.F90"

    run restore
    assert_success
    assert_output --partial "CAM restored to stock state"
    run cat "${CAM_DIR}/src/stock.F90"
    assert_output "stock source"
}

@test "lib_cam_restore: succeeds when no checksum file is present" {
    make_snapshot "stock source"
    rm -f "${SNAPSHOT_CHECKSUM}"
    echo "dirty" > "${CAM_DIR}/src/stock.F90"

    run restore
    assert_success
    run cat "${CAM_DIR}/src/stock.F90"
    assert_output "stock source"
}

@test "lib_cam_restore: returns 1 on checksum mismatch, tree untouched" {
    make_snapshot "stock source"
    # Corrupt the snapshot after the checksum was recorded.
    echo "corrupt" >> "${SNAPSHOT_PATH}"
    echo "modified" > "${CAM_DIR}/src/stock.F90"

    run restore
    [ "$status" -eq 1 ]
    assert_output --partial "checksum mismatch"
    # Must not have extracted anything on a verify failure.
    run cat "${CAM_DIR}/src/stock.F90"
    assert_output "modified"
}

@test "lib_cam_restore: passing an explicit empty checksum path skips verification" {
    make_snapshot "stock source"
    echo "dirty" > "${CAM_DIR}/src/stock.F90"

    # Caller may pass an absent checksum path; verification is simply skipped.
    run cam_restore_from_snapshot "${SNAPSHOT_PATH}" "${BATS_TEST_TMPDIR}/nope.sha256" "${COMPONENTS_DIR}"
    assert_success
    run cat "${CAM_DIR}/src/stock.F90"
    assert_output "stock source"
}
