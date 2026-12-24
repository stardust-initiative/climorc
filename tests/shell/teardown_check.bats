#!/usr/bin/env bats

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/teardown_check.sh"
    stub_job_records   # all history saved, unless a test says otherwise
}

# Mark the fixture's test_case as synced (so verify reports it synced).
_mark_synced() {
    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [{"dest": "s3://b/runs/test", "timestamp": "2026-04-15T10:00:00Z"}]
}
JSON
}

# ---------------------------------------------------------------------------
# Basic behaviour
# ---------------------------------------------------------------------------

@test "teardown_check: --help exits 0 and shows usage" {
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "Usage:"
}

@test "teardown_check: unknown option exits 2" {
    run bash "${SCRIPT}" --bogus
    [ "$status" -eq 2 ]
}

@test "teardown_check: missing squeue exits 2 (not a controller)" {
    export SQUEUE_CMD="/nonexistent/squeue"
    run bash "${SCRIPT}"
    [ "$status" -eq 2 ]
    assert_output --partial "squeue not found"
    # JSON summary still emitted as the last line
    run bash -c "bash '${SCRIPT}' 2>/dev/null | tail -1"
    assert_output --partial '"safe":false'
}

# ---------------------------------------------------------------------------
# Safe / unsafe verdicts
# ---------------------------------------------------------------------------

@test "teardown_check: clean cluster (no jobs, all synced) exits 0" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue            # no active jobs
    stub_sync_cmd_real
    run bash "${SCRIPT}"
    assert_success
    assert_output --partial "PASS: no active Slurm jobs."
    assert_output --partial "PASS: all local cases are synced."
    assert_output --partial "safe to destroy"
}

@test "teardown_check: active job makes it unsafe (exit 1)" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue "123|alice|mycase|RUNNING"
    stub_sync_cmd_real
    run bash "${SCRIPT}"
    [ "$status" -eq 1 ]
    assert_output --partial "FAIL: 1 active job(s)"
    assert_output --partial "job 123 (alice)"
}

@test "teardown_check: unsynced case makes it unsafe (exit 1)" {
    stub_cloud_detection aws
    create_case_fixtures   # test_case has no .cesm-sync.json -> unsynced
    stub_squeue
    stub_sync_cmd_real
    run bash "${SCRIPT}"
    [ "$status" -eq 1 ]
    assert_output --partial "FAIL: 1 unsynced case(s)"
    assert_output --partial "test_case"
}

@test "teardown_check: both active job and unsynced case (exit 1)" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue "9|bob|run|PENDING"
    stub_sync_cmd_real
    run bash "${SCRIPT}"
    [ "$status" -eq 1 ]
    assert_output --partial "FAIL: 1 active job(s)"
    assert_output --partial "FAIL: 1 unsynced case(s)"
}

# ---------------------------------------------------------------------------
# JSON summary
# ---------------------------------------------------------------------------

@test "teardown_check: --json prints only the JSON summary" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue
    stub_sync_cmd_real
    run bash "${SCRIPT}" --json
    assert_success
    refute_output --partial "PASS:"
    refute_output --partial "FAIL:"
    # Exactly one line, and it is valid JSON with the expected keys.
    [ "${#lines[@]}" -eq 1 ]
    run python3 -c "
import json, sys
d = json.loads('''${output}''')
assert d['safe'] is True
assert d['active_jobs'] == 0
assert d['unsynced'] == 0
assert isinstance(d['unsynced_cases'], list)
assert d['custom_data_present'] is False
assert d['custom_data_files'] == 0
assert 'custom_data_dir' in d
assert isinstance(d['other_users'], list)
assert isinstance(d['warnings'], list)
print('OK')
"
    assert_output "OK"
}

@test "teardown_check: JSON reports unsynced cases by name" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue
    stub_sync_cmd_real
    run bash "${SCRIPT}" --json
    [ "$status" -eq 1 ]
    run python3 -c "
import json
d = json.loads('''${output}''')
assert d['safe'] is False
assert d['unsynced'] == 1
assert 'test_case' in d['unsynced_cases']
print('OK')
"
    assert_output "OK"
}

# ---------------------------------------------------------------------------
# Warnings never flip the exit code
# ---------------------------------------------------------------------------

@test "teardown_check: other-users check ignores ssm-user/root/self" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue
    stub_sync_cmd_real
    # Stub `who` to emit the operator's own login, the SSM session pseudo-user,
    # root, and one genuine other scientist.
    local bin_dir="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin_dir}"
    cat > "${bin_dir}/who" << WHO
#!/bin/bash
echo "ssm-user pts/0 2026-01-01 00:00"
echo "root     pts/1 2026-01-01 00:00"
echo "$(id -un) pts/2 2026-01-01 00:00"
echo "alice    pts/3 2026-01-01 00:00"
WHO
    chmod +x "${bin_dir}/who"
    export WHO_CMD="${bin_dir}/who"
    run bash "${SCRIPT}" --json
    assert_success
    run python3 -c "
import json
d = json.loads('''${output}''')
assert 'ssm-user' not in d['other_users'], d['other_users']
assert 'root' not in d['other_users'], d['other_users']
assert 'alice' in d['other_users'], d['other_users']
print('OK')
"
    assert_output "OK"
}

@test "teardown_check: custom-data present WARNs but stays safe (exit 0)" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue
    stub_sync_cmd_real
    mkdir -p "${CESM_DATA_ROOT}/custom-data/forcing/example"
    echo "netcdf" > "${CESM_DATA_ROOT}/custom-data/forcing/example/input.nc"
    run bash "${SCRIPT}"
    assert_success                       # WARN never flips the exit code
    assert_output --partial "custom input NOT"
    assert_output --partial "safe to destroy"
}

@test "teardown_check: JSON reports custom_data_present/files when non-empty" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue
    stub_sync_cmd_real
    mkdir -p "${CESM_DATA_ROOT}/custom-data"
    echo a > "${CESM_DATA_ROOT}/custom-data/inj1.nc"
    echo b > "${CESM_DATA_ROOT}/custom-data/inj2.nc"
    run bash "${SCRIPT}" --json
    assert_success
    run python3 -c "
import json
d = json.loads('''${output}''')
assert d['safe'] is True, d
assert d['custom_data_present'] is True, d
assert d['custom_data_files'] == 2, d
assert d['custom_data_dir'].endswith('/custom-data'), d
print('OK')
"
    assert_output "OK"
}

@test "teardown_check: JSON custom_data_present false when dir absent" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue
    stub_sync_cmd_real
    run bash "${SCRIPT}" --json
    assert_success
    run python3 -c "
import json
d = json.loads('''${output}''')
assert d['custom_data_present'] is False, d
assert d['custom_data_files'] == 0, d
print('OK')
"
    assert_output "OK"
}

# ---------------------------------------------------------------------------
# A mandatory check that cannot run is an ERROR, never "safe" (#266)
# ---------------------------------------------------------------------------

# _stub_cmd NAME EXIT [STDOUT] [STDERR]: a tool that prints and exits as told.
_stub_cmd() {
    local bin_dir="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin_dir}"
    printf '%s' "${3:-}" > "${bin_dir}/$1.out"
    printf '%s' "${4:-}" > "${bin_dir}/$1.err"
    cat > "${bin_dir}/$1" << STUB
#!/bin/bash
cat "${bin_dir}/$1.out"
cat "${bin_dir}/$1.err" >&2
exit $2
STUB
    chmod +x "${bin_dir}/$1"
    echo "${bin_dir}/$1"
}

# _assert_unknown FIELD: the JSON summary (last line of $output) says
# safe:false, FIELD is null (unknown, not zero), and error is set.
_assert_unknown() {
    local summary
    summary="$(printf '%s\n' "$output" | tail -1)"
    run python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["safe"] is False, d
assert d[sys.argv[2]] is None, d
assert d["error"], d
print("OK")
' "$summary" "$1"
    assert_output "OK"
}

@test "teardown_check: failing squeue is an error, not zero jobs (exit 2)" {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_sync_cmd_real
    SQUEUE_CMD="$(_stub_cmd squeue 9 '' 'slurm_load_jobs error: Unable to contact slurm controller')"
    export SQUEUE_CMD
    run bash "${SCRIPT}"
    [ "$status" -eq 2 ]
    assert_output --partial "could not list Slurm jobs"
    assert_output --partial "Unable to contact slurm controller"
    refute_output --partial "PASS: no active Slurm jobs"
    refute_output --partial "PASS: safe to destroy"
    run bash "${SCRIPT}" --json
    [ "$status" -eq 2 ]
    _assert_unknown active_jobs
}

@test "teardown_check: missing sync command is an error (exit 2)" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue
    export SYNC_CMD="/nonexistent/sync-cesm-data"
    run bash "${SCRIPT}" --json
    [ "$status" -eq 2 ]
    _assert_unknown unsynced
}

@test "teardown_check: failing sync verify is an error, not zero unsynced (exit 2)" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue
    SYNC_CMD="$(_stub_cmd sync-cesm-data 7 '' 'boom: bucket unreachable')"
    export SYNC_CMD
    run bash "${SCRIPT}"
    [ "$status" -eq 2 ]
    assert_output --partial "exited 7"
    assert_output --partial "bucket unreachable"
    run bash "${SCRIPT}" --json
    [ "$status" -eq 2 ]
    _assert_unknown unsynced
}

@test "teardown_check: empty sync verify output is an error (exit 2)" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue
    SYNC_CMD="$(_stub_cmd sync-cesm-data 0 '')"
    export SYNC_CMD
    run bash "${SCRIPT}" --json
    [ "$status" -eq 2 ]
    _assert_unknown unsynced
}

@test "teardown_check: non-JSON sync verify output is an error (exit 2)" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue
    SYNC_CMD="$(_stub_cmd sync-cesm-data 0 'No cases directory found at /x')"
    export SYNC_CMD
    run bash "${SCRIPT}" --json
    [ "$status" -eq 2 ]
    _assert_unknown unsynced
}

@test "teardown_check: sync verify entries of the wrong shape are an error (exit 2)" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue
    SYNC_CMD="$(_stub_cmd sync-cesm-data 0 '[{"case":"a","synced":"no"}]')"
    export SYNC_CMD
    run bash "${SCRIPT}" --json
    [ "$status" -eq 2 ]
    _assert_unknown unsynced
}

@test "teardown_check: a broken check still reports the counts it could get" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue "5|carol|run|RUNNING"
    export SYNC_CMD="/bin/false"
    run bash "${SCRIPT}" --json
    [ "$status" -eq 2 ]
    run python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["safe"] is False and d["active_jobs"] == 1 and d["unsynced"] is None, d
print("OK")
' "$output"
    assert_output "OK"
}

@test "teardown_check: valid empty squeue and empty case list still pass (exit 0)" {
    stub_cloud_detection aws
    stub_squeue
    SYNC_CMD="$(_stub_cmd sync-cesm-data 0 '[]')"
    export SYNC_CMD
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    run bash "${SCRIPT}" --json
    assert_success
    run python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["safe"] is True and d["error"] is None, d
assert d["active_jobs"] == 0 and d["unsynced"] == 0, d
print("OK")
' "$output"
    assert_output "OK"
}

@test "teardown_check: fresh cluster with no cases dir passes via the real sync script" {
    stub_cloud_detection aws
    stub_squeue
    stub_sync_cmd_real
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/fresh"   # no cases/ at all
    mkdir -p "${CESM_DATA_ROOT}"
    run bash "${SCRIPT}" --json
    assert_success
    assert_output --partial '"safe":true'
}

@test "teardown_check: blank or multiline case identifiers are unknown, never safe" {
    stub_cloud_detection aws
    create_case_fixtures
    stub_squeue
    for payload in '[{"case":"","synced":false}]' '[{"case":"   ","synced":false}]' '[{"case":"a\nother","synced":false}]' '[{"case":"a\rother","synced":false}]'; do
        SYNC_CMD="$(_stub_cmd sync-cesm-data 0 "$payload")"
        export SYNC_CMD
        run bash "${SCRIPT}" --json
        [ "$status" -eq 2 ]
        _assert_unknown unsynced
    done
}

# ---------------------------------------------------------------------------
# Job history (Slurm accounting kept in the data bucket)
# ---------------------------------------------------------------------------

_clean() {
    stub_cloud_detection aws
    create_case_fixtures
    _mark_synced
    stub_squeue
    stub_sync_cmd_real
}

@test "teardown_check: flushes the job history and passes when it is all in the bucket" {
    _clean
    run bash "${SCRIPT}"
    assert_success
    assert_output --partial "PASS: job history in the bucket (3 job(s))."
    run cat "${BATS_TEST_TMPDIR}/bin/job_records_args"
    assert_output "--flush"
    run bash -c "bash '${SCRIPT}' --json"
    assert_output --partial '"history_jobs":3'
    assert_output --partial '"unsaved_jobs":0'
}

@test "teardown_check: job history missing from the bucket makes it unsafe (exit 1)" {
    _clean
    stub_job_records '{"accounting": true, "jobs": 3, "jobs_missing": 2, "event_days": 1, "event_days_missing": 1, "uploaded": 0, "errors": []}' 1
    run bash "${SCRIPT}"
    [ "$status" -eq 1 ]
    assert_output --partial "FAIL: job history not in the bucket — 2 job(s), 1 day(s) of node events."
    run bash -c "bash '${SCRIPT}' --json"
    assert_output --partial '"safe":false'
    assert_output --partial '"unsaved_jobs":2'
}

@test "teardown_check: an upload error is an error (exit 2), not a count" {
    _clean
    stub_job_records '{"accounting": true, "jobs": 0, "jobs_missing": 0, "event_days": 0, "event_days_missing": 0, "uploaded": 0, "errors": ["gcloud failed: denied"]}' 1
    run bash "${SCRIPT}"
    [ "$status" -eq 2 ]
    assert_output --partial "could not save the job history — gcloud failed: denied"
    run bash -c "bash '${SCRIPT}' --json"
    assert_output --partial '"unsaved_jobs":null'
}

@test "teardown_check: no Slurm accounting is a WARN, not a FAIL" {
    _clean
    stub_job_records '{"accounting": false, "jobs": 0, "jobs_missing": 0, "event_days": 0, "event_days_missing": 0, "uploaded": 0, "errors": []}'
    run bash "${SCRIPT}"
    assert_success
    assert_output --partial "WARN: no Slurm accounting on this cluster"
}

@test "teardown_check: a cluster without the job-record writer cannot pass (exit 2)" {
    _clean
    export JOB_RECORDS_CMD="/nonexistent/climorc-job-records"
    run bash "${SCRIPT}"
    [ "$status" -eq 2 ]
    assert_output --partial "cluster configure <alias>"
}

@test "teardown_check: unreadable flush output is an error (exit 2)" {
    _clean
    stub_job_records 'Traceback (most recent call last):' 1
    run bash "${SCRIPT}"
    [ "$status" -eq 2 ]
    assert_output --partial "output unreadable"
}
