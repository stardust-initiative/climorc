#!/usr/bin/env bats

# Tests for shared/scripts/set_case_env.sh — the env setup sourced before every
# CESM build/run. It must (a) refuse to run outside a case dir, (b) parse the
# MPILIB out of README.case and default sensibly, (c) reject unknown mpilibs,
# and (d) point EXEROOT at shared bld_cases storage. A regression here silently
# breaks builds with confusing linker errors.
#
# Sourced (uses `return`), so each test sources it from a fixture case dir with
# mocked ./xmlquery / ./xmlchange and a curl stub (cloud detect -> unknown).

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/set_case_env.sh"
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    mkdir -p "${CESM_DATA_ROOT}"

    # curl stub so cloud detection fails fast to "unknown" (no 1s metadata wait)
    BIN="${BATS_TEST_TMPDIR}/bin"; mkdir -p "${BIN}"
    printf '#!/usr/bin/env bash\nexit 1\n' > "${BIN}/curl"
    chmod +x "${BIN}/curl"
    export PATH="${BIN}:${PATH}"
}

# Build a fixture case dir. $1 = README.case contents.
_make_case() {
    CASE="${BATS_TEST_TMPDIR}/case"
    mkdir -p "${CASE}"
    printf '%s\n' "$1" > "${CASE}/README.case"
    cat > "${CASE}/xmlquery" << 'STUB'
#!/usr/bin/env bash
case "$1" in
    CASEROOT) echo "${PWD}" ;;
    CASE)     echo "fixture_case" ;;
    EXEROOT)  echo "/shared/cesm/CESM2.1.5/bld_cases/fixture_case" ;;
esac
STUB
    cat > "${CASE}/xmlchange" << 'STUB'
#!/usr/bin/env bash
echo "$*" >> "${PWD}/xmlchange.log"
STUB
    chmod +x "${CASE}/xmlquery" "${CASE}/xmlchange"
}

# Source the script from inside the case dir; capture combined output + rc.
_source() {
    run bash -c "cd '${CASE}' && source '${SCRIPT}'"
}

@test "set_case_env: parses (bash -n)" {
    run bash -n "${SCRIPT}"
    assert_success
}

@test "set_case_env: errors when not in a case dir (no README.case)" {
    mkdir -p "${BATS_TEST_TMPDIR}/notacase"
    run bash -c "cd '${BATS_TEST_TMPDIR}/notacase' && source '${SCRIPT}'"
    assert_failure
    assert_output --partial "README.case not found"
}

@test "set_case_env: defaults MPILIB to openmpi when --mpilib is absent" {
    _make_case "create_newcase --case fixture --compset X --res f19_g17"
    _source
    assert_success
    assert_output --partial "defaulting to openmpi"
    assert_output --partial "MPILIB=openmpi"
}

@test "set_case_env: honors an explicit --mpilib mpi-serial" {
    _make_case "create_newcase --case fixture --mpilib mpi-serial --res f19_g17"
    _source
    assert_success
    assert_output --partial "mpi-serial build"
    assert_output --partial "netcdf-serial"
}

@test "set_case_env: rejects an unknown mpilib" {
    _make_case "create_newcase --case fixture --mpilib intelmpi --res f19_g17"
    _source
    assert_failure
    assert_output --partial "Unknown mpilib"
}

@test "set_case_env: points EXEROOT at shared bld_cases storage" {
    _make_case "create_newcase --case fixture --compset X --res f19_g17"
    _source
    assert_success
    run cat "${CASE}/xmlchange.log"
    assert_output --partial "EXEROOT=${CESM_DATA_ROOT}/CESM2.1.5/bld_cases/fixture_case"
}

@test "set_case_env: EXEROOT follows CESM_VERSION for side-by-side 2.2.0 (#159)" {
    # A 2.2.0 case must build under its own tree, not CESM2.1.5/bld_cases.
    _make_case "create_newcase --case fixture --compset X --res f19_g17"
    run bash -c "cd '${CASE}' && export CESM_VERSION=2.2.0 && source '${SCRIPT}'"
    assert_success
    run cat "${CASE}/xmlchange.log"
    assert_output --partial "EXEROOT=${CESM_DATA_ROOT}/CESM2.2.0/bld_cases/fixture_case"
}
