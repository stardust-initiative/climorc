#!/usr/bin/env bash

# Shared helpers for bats shell tests

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

load "${REPO_ROOT}/tests/bats_helpers/bats-support/load"
load "${REPO_ROOT}/tests/bats_helpers/bats-assert/load"
load "${REPO_ROOT}/tests/bats_helpers/bats-file/load"

# Create a fake log directory with sample log files for testing.
# Sets CESM_DATA_ROOT to $BATS_TEST_TMPDIR so scripts resolve logs at
# $CESM_DATA_ROOT/logs.
create_log_fixtures() {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}"
    local log_dir="${CESM_DATA_ROOT}/logs"
    mkdir -p "${log_dir}"

    # Create input sync logs with different timestamps
    cat > "${log_dir}/sync-input-20260101-100000.log" << 'EOF'
[2026-01-01 10:00:00] Starting input sync
[2026-01-01 10:00:05] Syncing file1.nc
[2026-01-01 10:00:10] Syncing file2.nc
[2026-01-01 10:00:15] Input sync complete
EOF

    cat > "${log_dir}/sync-input-20260102-120000.log" << 'EOF'
[2026-01-02 12:00:00] Starting input sync
[2026-01-02 12:00:05] ERROR: Failed to sync file3.nc
[2026-01-02 12:00:10] WARNING: Retrying file3.nc
[2026-01-02 12:00:15] Syncing file3.nc
[2026-01-02 12:00:20] Input sync complete
EOF

    # Create output sync logs
    cat > "${log_dir}/sync-output-20260103-140000.log" << 'EOF'
[2026-01-03 14:00:00] Starting output sync for case test_case
[2026-01-03 14:00:05] Uploading run directory
[2026-01-03 14:00:10] FAIL: Upload interrupted
[2026-01-03 14:00:15] Retrying upload
[2026-01-03 14:00:20] Output sync complete
EOF

    # Ensure deterministic ordering via mtime
    touch -t 202601011000 "${log_dir}/sync-input-20260101-100000.log"
    touch -t 202601021200 "${log_dir}/sync-input-20260102-120000.log"
    touch -t 202601031400 "${log_dir}/sync-output-20260103-140000.log"
}

# Create no-op stubs for cloud CLIs (aws, gsutil, gcloud) in
# $BATS_TEST_TMPDIR/bin/ and prepend that directory to PATH.
# Each invocation is logged to $BATS_TEST_TMPDIR/bin/cli_calls.log.
# The gcloud stub returns a project ID for "config get-value project".
stub_cloud_clis() {
    local bin_dir="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin_dir}"

    # --- aws stub ---
    cat > "${bin_dir}/aws" << 'STUB'
#!/bin/bash
echo "aws $*" >> "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
cat > /dev/null 2>/dev/null || true
exit 0
STUB
    chmod +x "${bin_dir}/aws"

    # --- gsutil stub ---
    # GSUTIL_EXIT lets a test drive a transfer failure; unset behaves as before.
    # GSUTIL_STDOUT emits gsutil's own diagnostics, which the caller tees into its
    # log — needed to exercise code that reconciles an exit status against *what*
    # failed (e.g. directory-placeholder errors).
    cat > "${bin_dir}/gsutil" << 'STUB'
#!/bin/bash
echo "gsutil $*" >> "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
cat > /dev/null 2>/dev/null || true
if [ -n "${GSUTIL_STDOUT:-}" ]; then printf '%s\n' "${GSUTIL_STDOUT}"; fi
exit "${GSUTIL_EXIT:-0}"
STUB
    chmod +x "${bin_dir}/gsutil"

    # --- gcloud stub ---
    cat > "${bin_dir}/gcloud" << 'STUB'
#!/bin/bash
echo "gcloud $*" >> "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
if [[ "$*" == *"config get-value project"* ]]; then
    echo "test-project-id"
fi
cat > /dev/null 2>/dev/null || true
exit 0
STUB
    chmod +x "${bin_dir}/gcloud"

    export PATH="${bin_dir}:${PATH}"
}

# Create a CESM case directory structure under $BATS_TEST_TMPDIR/cesm/
# suitable for testing sync_output.sh.
# Sets CESM_DATA_ROOT to $BATS_TEST_TMPDIR/cesm.
create_case_fixtures() {
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    local case_dir="${CESM_DATA_ROOT}/cases/test_case"
    mkdir -p "${case_dir}/timing"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5/output/test_case"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5/archive/test_case"
    mkdir -p "${CESM_DATA_ROOT}/logs"

    # Minimal XML files so auto-detect works
    echo '<file id="env_case"/>' > "${case_dir}/env_case.xml"
    cat > "${case_dir}/env_run.xml" << 'XML'
<file>
  <entry id="STOP_OPTION" value="ndays"/>
  <entry id="STOP_N" value="5"/>
</file>
XML
    touch "${case_dir}/case.submit"
    echo "create_newcase --case test_case --compset X --res f19_g17" > "${case_dir}/README.case"
}

# Mock cloud detection for testing.
# Sets CLOUD_PROVIDER env var which shared scripts check before calling
# detect_cloud_provider().
stub_cloud_detection() {
    local cloud="${1:?usage: stub_cloud_detection <aws|gcp>}"
    export CLOUD_PROVIDER="$cloud"
}

# Create a fake `squeue` for teardown_check.sh tests and point SQUEUE_CMD at it.
# Each argument becomes one output line (the script reads '%i|%u|%j|%T'), so
# pass e.g. "123|alice|mycase|RUNNING". With no args, squeue prints nothing
# (i.e. no active jobs).
stub_squeue() {
    local bin_dir="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin_dir}"
    local out_file="${bin_dir}/squeue_output"
    : > "${out_file}"
    local line
    for line in "$@"; do
        printf '%s\n' "$line" >> "${out_file}"
    done
    cat > "${bin_dir}/squeue" << STUB
#!/bin/bash
cat "${out_file}"
exit 0
STUB
    chmod +x "${bin_dir}/squeue"
    export SQUEUE_CMD="${bin_dir}/squeue"
}

# Point cluster-teardown-check's `sync-cesm-data --verify --json` at the real
# repo sync_output.sh so the integration exercises actual sync-status logic.
# Installs a one-line wrapper (SYNC_CMD must be a single executable) and sets
# SQUEUE_CMD default — CLOUD_PROVIDER should be stubbed by the caller.
stub_sync_cmd_real() {
    local bin_dir="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin_dir}"
    cat > "${bin_dir}/sync-cesm-data" << STUB
#!/bin/bash
exec bash "${REPO_ROOT}/shared/scripts/sync_output.sh" "\$@"
STUB
    chmod +x "${bin_dir}/sync-cesm-data"
    export SYNC_CMD="${bin_dir}/sync-cesm-data"
}

# Stub climorc-job-records: `--flush` prints the given JSON summary (default: all
# history saved) and exits with the given status. Used by teardown_check.
stub_job_records() {
    local summary="${1:-{\"accounting\": true, \"jobs\": 3, \"jobs_missing\": 0, \"event_days\": 1, \"event_days_missing\": 0, \"uploaded\": 0, \"errors\": []\}}"
    local rc="${2:-0}"
    local bin_dir="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin_dir}"
    printf '%s\n' "${summary}" > "${bin_dir}/job_records_output"
    cat > "${bin_dir}/climorc-job-records" << STUB
#!/bin/bash
echo "\$@" > "${bin_dir}/job_records_args"
cat "${bin_dir}/job_records_output"
exit ${rc}
STUB
    chmod +x "${bin_dir}/climorc-job-records"
    export JOB_RECORDS_CMD="${bin_dir}/climorc-job-records"
    export JOB_RECORDS_NO_SUDO=1
}
