#!/usr/bin/env bats

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/view_sync_logs.sh"
}

# --help

@test "--help exits 0 and shows usage" {
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "Usage:"
    assert_output --partial "LOG DIRECTORY"
}

# Unknown option

@test "unknown option exits 1" {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}"
    run bash "${SCRIPT}" --bogus
    assert_failure
    assert_output --partial "Unknown option"
}

# Missing log directory

@test "missing log directory exits 1" {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/nonexistent"
    run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "No log directory found"
}

# Default mode — list files

@test "default mode lists log files" {
    create_log_fixtures
    run bash "${SCRIPT}"
    assert_success
    assert_output --partial "sync-input-20260101-100000.log"
    assert_output --partial "sync-output-20260103-140000.log"
}

# Default mode — no files

@test "default mode with no log files shows message" {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}"
    mkdir -p "${CESM_DATA_ROOT}/logs"
    run bash "${SCRIPT}"
    assert_success
    assert_output --partial "No log files found"
}

# --stats

@test "--stats counts input and output logs" {
    create_log_fixtures
    run bash "${SCRIPT}" --stats
    assert_success
    assert_output --partial "Input sync logs:  2"
    assert_output --partial "Output sync logs: 1"
}

# --stats with empty dir

@test "--stats with empty dir shows 0 counts" {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}"
    mkdir -p "${CESM_DATA_ROOT}/logs"
    run bash "${SCRIPT}" --stats
    assert_success
    assert_output --partial "Input sync logs:  0"
    assert_output --partial "Output sync logs: 0"
}

# --latest

@test "--latest shows most recent log content" {
    create_log_fixtures
    run bash "${SCRIPT}" --latest
    assert_success
    # Most recent by mtime is sync-output-20260103-140000.log
    assert_output --partial "sync-output-20260103-140000.log"
    assert_output --partial "Starting output sync for case test_case"
}

# --latest with no files

@test "--latest with no log files exits 1" {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}"
    mkdir -p "${CESM_DATA_ROOT}/logs"
    run bash "${SCRIPT}" --latest
    assert_failure
    assert_output --partial "No log files found"
}

# --errors

@test "--errors filters ERROR/WARN/FAIL lines" {
    create_log_fixtures
    run bash "${SCRIPT}" --errors
    assert_success
    assert_output --partial "ERROR: Failed to sync file3.nc"
    assert_output --partial "WARNING: Retrying file3.nc"
    assert_output --partial "FAIL: Upload interrupted"
    # Normal lines should not appear
    refute_output --partial "Input sync complete"
}

# --errors with no matches

@test "--errors with clean logs shows header only" {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}"
    mkdir -p "${CESM_DATA_ROOT}/logs"
    # Create a log with no errors
    echo "All good here" > "${CESM_DATA_ROOT}/logs/sync-input-clean.log"
    run bash "${SCRIPT}" --errors
    assert_success
    assert_output --partial "Errors and warnings"
    refute_output --partial "ERROR"
}

# --latest --errors combined

@test "--latest --errors filters errors from latest log only" {
    create_log_fixtures
    run bash "${SCRIPT}" --latest --errors
    assert_success
    # Latest is sync-output with FAIL line
    assert_output --partial "FAIL: Upload interrupted"
    # Errors from older logs should not appear
    refute_output --partial "ERROR: Failed to sync file3.nc"
}

# CESM_DATA_ROOT env var

@test "CESM_DATA_ROOT overrides default log directory" {
    create_log_fixtures
    # Verify help output reflects custom path
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "${BATS_TEST_TMPDIR}/logs"
}
