#!/usr/bin/env bats

# Tests for shared/scripts/apply-cesm-mods — focused on the CAM-restore wiring.
#
# apply-cesm-mods runs cloud detection + secret fetch + git clone at load, so it
# can't be sourced or run end-to-end here (that path is the mods e2e test). The
# CAM verify/extract behaviour lives in lib_cam_restore.sh and is covered by
# lib_cam_restore.bats; these tests lock in that apply-cesm-mods delegates to
# that shared helper instead of carrying its own copy of the restore block.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/apply-cesm-mods"
}

@test "apply-cesm-mods: parses (bash -n)" {
    run bash -n "${SCRIPT}"
    assert_success
}

@test "apply-cesm-mods: sources the shared CAM-restore helper" {
    run grep -Eq '\. +"\$CAM_RESTORE_LIB"' "${SCRIPT}"
    assert_success
    run grep -q 'lib_cam_restore.sh' "${SCRIPT}"
    assert_success
}

@test "apply-cesm-mods: delegates restore to cam_restore_from_snapshot" {
    run grep -q 'cam_restore_from_snapshot' "${SCRIPT}"
    assert_success
}

@test "apply-cesm-mods: no longer carries its own inline tar-restore block" {
    # The duplicated 'tar xzf <snapshot>' restore now lives only in the helper.
    run grep -q 'tar xzf .*SNAPSHOT_PATH' "${SCRIPT}"
    assert_failure
}

@test "apply-cesm-mods: keeps its own warn+prompt for a missing snapshot" {
    # This is the policy that differs from restore-cam (which hard-errors).
    run grep -q 'Continue anyway?' "${SCRIPT}"
    assert_success
}
