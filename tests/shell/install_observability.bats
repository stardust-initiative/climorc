#!/usr/bin/env bats

# Tests for aws/bakery/cesm-hpc/provision/install_observability.sh
#
# This script only compiles
# Darshan from source. otelcol-contrib, prometheus-slurm-exporter, their
# systemd units, drop-ins, crons, and the compute-init service are all
# Ansible-managed (shared/ansible/roles/observability-base and
# aws/ansible/roles/aws-packages); their bats coverage moved with them.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/aws/bakery/cesm-hpc/provision/install_observability.sh"
}

# ---------------------------------------------------------------------------
# Script content verification
# ---------------------------------------------------------------------------

@test "install script exists and is valid bash" {
    assert_file_exists "${SCRIPT}"
    run bash -n "${SCRIPT}"
    assert_success
}

@test "installs Darshan runtime and util" {
    run grep "darshan-runtime" "${SCRIPT}"
    assert_success
    run grep "darshan-util" "${SCRIPT}"
    assert_success
}

@test "builds Darshan with MPI support" {
    run grep "CC=mpicc" "${SCRIPT}"
    assert_success
}

@test "configures Darshan log path and job ID env" {
    run grep -A5 "darshan-runtime" "${SCRIPT}"
    assert_success
    assert_output --partial "--with-log-path=/shared/cesm/logs/darshan"
    assert_output --partial "--with-jobid-env=SLURM_JOB_ID"
}

@test "Darshan parser script still exists and is valid bash" {
    # Still in shared/bakery/ — the Ansible role copies it from there to
    # /usr/local/bin/parse-darshan-logs at apply time.
    local parser="${REPO_ROOT}/shared/bakery/parse_darshan_logs.sh"
    assert_file_exists "${parser}"
    run bash -n "${parser}"
    assert_success
}
