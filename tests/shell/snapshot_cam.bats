#!/usr/bin/env bats

# Tests for shared/scripts/snapshot_cam.sh — the script that resets the shared
# CAM tree to stock and creates the restore snapshot used by apply-cesm-mods.
# A broken snapshot silently contaminates every subsequent build, so the
# safety invariants (run-as-root, git-repo guard, clean-before-snapshot,
# atomic write, integrity checksum, previous-snapshot backup) are worth pinning.
#
# git and id are mocked; tar/sha256sum/du run for real against a tiny fixture.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/snapshot_cam.sh"

    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    export HOME="${BATS_TEST_TMPDIR}/home"
    mkdir -p "${HOME}"

    # CAM tree the script resets + tars: .../components/cam with a .git marker.
    CAM_DIR="${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5/components/cam"
    mkdir -p "${CAM_DIR}/.git" "${CAM_DIR}/src"
    echo "stock source" > "${CAM_DIR}/src/stock.F90"

    # --- mocks: id (uid) and git (no real repo ops) ---
    BIN="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${BIN}"

    cat > "${BIN}/id" << 'STUB'
#!/usr/bin/env bash
[ "$1" = "-u" ] && echo "${MOCK_UID:-0}"
STUB

    cat > "${BIN}/git" << 'STUB'
#!/usr/bin/env bash
[ "$1" = "-C" ] && shift 2
sub="$1"; shift || true
case "$sub" in
    config|checkout|clean) exit 0 ;;
    log) echo "abc1234 stock CAM commit"; exit 0 ;;
    status)
        # --porcelain (clean-check) and --short both print a line only if dirty
        [ -n "${GIT_DIRTY}" ] && echo " M src/stock.F90"
        exit 0 ;;
    *) exit 0 ;;
esac
STUB
    chmod +x "${BIN}/id" "${BIN}/git"
    export PATH="${BIN}:${PATH}"
}

@test "snapshot_cam: parses (bash -n)" {
    run bash -n "${SCRIPT}"
    assert_success
}

@test "snapshot_cam: refuses to run as non-root" {
    MOCK_UID=1000 run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "must be run as root"
}

@test "snapshot_cam: fails when CAM dir is not a git repo" {
    rm -rf "${CAM_DIR}/.git"
    run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "is not a git repository"
}

@test "snapshot_cam: happy path writes snapshot and checksum" {
    run bash "${SCRIPT}"
    assert_success
    assert_file_exist "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz"
    assert_file_exist "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz.sha256"
    # Snapshot is a valid gzip tar containing the cam tree
    run tar tzf "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz"
    assert_success
    assert_output --partial "cam/"
}

@test "snapshot_cam: stored checksum actually matches the snapshot" {
    bash "${SCRIPT}"
    run sha256sum -c "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz.sha256"
    assert_success
}

@test "snapshot_cam: leaves no .tmp partial behind on success" {
    bash "${SCRIPT}"
    run bash -c "ls ${CESM_DATA_ROOT}/*.tmp.* 2>/dev/null"
    assert_failure
}

@test "snapshot_cam: aborts if the tree is still dirty after reset" {
    GIT_DIRTY=1 run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "uncommitted changes after reset"
    # Must NOT have produced a snapshot from a dirty tree
    assert_file_not_exist "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz"
}

@test "snapshot_cam: backs up the previous snapshot before overwriting" {
    printf 'old snapshot' > "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz"
    run bash "${SCRIPT}"
    assert_success
    assert_file_exist "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz.bak"
    run cat "${CESM_DATA_ROOT}/cam-stock-snapshot.tar.gz.bak"
    assert_output "old snapshot"
}
