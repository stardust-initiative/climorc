#!/usr/bin/env bats

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/sync_output.sh"
    # The script now requires an explicit output bucket (no hardcoded default).
    # Provide one by default so the sync-path tests exercise normal operation;
    # tests that verify the missing-bucket guard unset this explicitly.
    export CESM_OUTPUT_BUCKET="gs://test-output-bucket"
}

# ---------------------------------------------------------------------------
# Generic tests (cloud-agnostic behaviour)
# ---------------------------------------------------------------------------
# These tests still need stub_cloud_detection because the script calls
# detect_cloud_provider() at startup (which would make curl calls).

@test "sync_output: --help exits 0 and shows usage" {
    stub_cloud_detection aws
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "Usage:"
}

@test "sync_output: unknown option exits 1" {
    stub_cloud_detection aws
    run bash "${SCRIPT}" --bogus
    assert_failure
    assert_output --partial "Unknown option"
}

@test "sync_output: missing description exits 1" {
    stub_cloud_detection aws
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case
    assert_failure
    assert_output --partial "Description is required"
}

@test "sync_output: no case name and not in case dir exits 1" {
    stub_cloud_detection aws
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}"
    cd "${BATS_TEST_TMPDIR}"
    run bash "${SCRIPT}" -d "some description"
    assert_failure
    assert_output --partial "Case name not provided"
}

@test "sync_output: nonexistent case exits 1" {
    stub_cloud_detection aws
    create_case_fixtures
    run bash "${SCRIPT}" -c nonexistent -d "desc"
    assert_failure
    assert_output --partial "Case directory not found"
}

@test "sync_output: auto-detects case from current directory" {
    stub_cloud_detection aws
    create_case_fixtures
    cd "${CESM_DATA_ROOT}/cases/test_case"
    run bash "${SCRIPT}" -d "test desc" --dry-run
    assert_success
    assert_output --partial "Auto-detected case name: test_case"
}

@test "sync_output: description sanitized of special characters" {
    stub_cloud_detection aws
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "hello world!@#" --dry-run
    assert_success
    # Run Folder should contain the sanitized version (no special chars)
    assert_output --regexp "Run Folder:.*cesm-hello-world"
    # The Run Folder line itself must not contain special characters
    local run_folder_line
    run_folder_line=$(echo "$output" | grep "^Run Folder:")
    [[ ! "$run_folder_line" =~ [!@#] ]]
}

@test "sync_output: description truncated beyond 50 chars" {
    stub_cloud_detection aws
    create_case_fixtures
    local long_desc="abcdefghij-abcdefghij-abcdefghij-abcdefghij-abcdefghij-extra"
    run bash "${SCRIPT}" -c test_case -d "${long_desc}" --dry-run
    assert_success
    # The Run Folder line should NOT contain the tail of the long description
    local run_folder_line
    run_folder_line=$(echo "$output" | grep "^Run Folder:")
    [[ ! "$run_folder_line" =~ extra ]]
}

@test "sync_output: dry-run lists upload targets" {
    stub_cloud_detection aws
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "test" --dry-run
    assert_success
    assert_output --partial "metadata.json"
    assert_output --partial "archive/"
    assert_output --partial "case/"
    assert_output --partial "logs/"
}

@test "sync_output: dry-run skips missing archive dir" {
    stub_cloud_detection aws
    create_case_fixtures
    rm -rf "${CESM_DATA_ROOT}/CESM2.1.5/archive/test_case"
    run bash "${SCRIPT}" -c test_case -d "test" --dry-run
    assert_success
    assert_output --partial "metadata.json"
    assert_output --partial "case/"
    refute_output --partial "-> ${CESM_DATA_ROOT}/CESM2.1.5/archive/"
}

@test "sync_output: CESM_VERSION=2.2.0 syncs from the CESM2.2.0 tree (#159)" {
    # A 2.2.0 case's output/archive live under CESM2.2.0/; a version-blind sync
    # would look in CESM2.1.5/ and find nothing, never reaching object store.
    stub_cloud_detection aws
    create_case_fixtures
    mkdir -p "${CESM_DATA_ROOT}/CESM2.2.0/output/test_case"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.2.0/archive/test_case"
    echo data > "${CESM_DATA_ROOT}/CESM2.2.0/archive/test_case/hist.nc"
    # Remove the 2.1.5 archive so the correct tree is unambiguous.
    rm -rf "${CESM_DATA_ROOT}/CESM2.1.5/archive/test_case"
    export CESM_VERSION=2.2.0
    run bash "${SCRIPT}" -c test_case -d "test" --dry-run
    assert_success
    assert_output --partial "${CESM_DATA_ROOT}/CESM2.2.0/archive/test_case"
    refute_output --partial "/CESM2.1.5/archive/"
}

# ---------------------------------------------------------------------------
# Output-bucket resolution (each cluster writes to its own bucket)
# ---------------------------------------------------------------------------

@test "sync_output: errors when no output bucket is configured" {
    stub_cloud_detection gcp
    create_case_fixtures
    unset CESM_OUTPUT_BUCKET
    run bash "${SCRIPT}" -c test_case -d "no bucket" --dry-run
    assert_failure
    assert_output --partial "No output bucket configured"
}

@test "sync_output: uses CESM_OUTPUT_BUCKET when set (no -b)" {
    stub_cloud_detection gcp
    create_case_fixtures
    export CESM_OUTPUT_BUCKET="gs://my-own-cluster-bucket"
    run bash "${SCRIPT}" -c test_case -d "test" --dry-run
    assert_success
    assert_output --partial "gs://my-own-cluster-bucket/output/runs/"
}

@test "sync_output: -b overrides CESM_OUTPUT_BUCKET" {
    stub_cloud_detection gcp
    create_case_fixtures
    export CESM_OUTPUT_BUCKET="gs://env-bucket"
    run bash "${SCRIPT}" -c test_case -d "test" -b gs://flag-bucket --dry-run
    assert_success
    assert_output --partial "gs://flag-bucket/output/runs/"
    refute_output --partial "gs://env-bucket"
}

# ---------------------------------------------------------------------------
# AWS-specific tests
# ---------------------------------------------------------------------------

@test "sync_output: custom bucket via -b (AWS)" {
    stub_cloud_detection aws
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "test" -b s3://my-bucket --dry-run
    assert_success
    assert_output --partial "s3://my-bucket"
}

@test "sync_output: full run with AWS stubs exits 0" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "full run test"
    assert_success
    assert_output --partial "Upload Complete"
}

@test "sync_output: full run calls aws s3 commands" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "check cli calls"
    assert_success
    # Verify aws s3 sync was called (for directory syncs)
    run cat "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    assert_output --partial "s3 sync"
    assert_output --partial "s3 cp"
}

@test "sync_output: case sync excludes mods git tree (AWS, issue #113)" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "exclude mods git"
    assert_success
    # The case/ sync must exclude the cloned mods repo's .git database.
    run cat "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    assert_output --partial "--exclude .cesm-mods/.git/*"
}

# ---------------------------------------------------------------------------
# GCP-specific tests
# ---------------------------------------------------------------------------

@test "sync_output: custom bucket via -b (GCP)" {
    stub_cloud_detection gcp
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "test" -b gs://my-bucket --dry-run
    assert_success
    assert_output --partial "gs://my-bucket"
}

@test "sync_output: full run with GCP stubs exits 0" {
    stub_cloud_detection gcp
    stub_cloud_clis
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "full run test"
    assert_success
    assert_output --partial "Upload Complete"
}

@test "sync_output: full run calls gsutil commands" {
    stub_cloud_detection gcp
    stub_cloud_clis
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "check cli calls"
    assert_success
    # Verify gsutil was called for rsync and cp
    run cat "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    assert_output --partial "gsutil cp"
    assert_output --partial "gsutil -m rsync"
}

@test "sync_output: case sync excludes mods git tree (GCP, issue #113)" {
    stub_cloud_detection gcp
    stub_cloud_clis
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "exclude mods git"
    assert_success
    # The case/ rsync regex must cover the cloned mods repo's .git database.
    run cat "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    assert_output --partial '\.cesm-mods/\.git/.*$'
}

# ---------------------------------------------------------------------------
# Batch mode tests
# ---------------------------------------------------------------------------

@test "sync_output: batch mode missing file exits 1" {
    stub_cloud_detection aws
    run bash "${SCRIPT}" -f /nonexistent/cases.csv
    assert_failure
    assert_output --partial "Batch file not found"
}

@test "sync_output: batch mode dry-run processes CSV rows" {
    stub_cloud_detection aws
    create_case_fixtures

    # Create a second case for multi-row testing
    local case2="${CESM_DATA_ROOT}/cases/second_case"
    mkdir -p "${case2}/timing"
    echo '<file id="env_case"/>' > "${case2}/env_case.xml"
    cat > "${case2}/env_run.xml" << 'XML'
<file>
  <entry id="STOP_OPTION" value="ndays"/>
  <entry id="STOP_N" value="3"/>
</file>
XML
    touch "${case2}/case.submit"
    echo "create_newcase --case second_case --compset X --res f19_g17" > "${case2}/README.case"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5/output/second_case"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5/archive/second_case"

    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    cat > "${csv}" << 'CSV'
test_case,first run description
second_case,second run description
CSV

    run bash "${SCRIPT}" -f "${csv}" -n
    assert_success
    assert_output --partial "Batch 001: case=test_case"
    assert_output --partial "Batch 002: case=second_case"
    assert_output --partial "[BATCH] test_case: SUCCESS"
    assert_output --partial "[BATCH] second_case: SUCCESS"
    assert_output --partial "Batch complete"
}

@test "sync_output: batch mode skips comments and blank lines" {
    stub_cloud_detection aws
    create_case_fixtures
    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    cat > "${csv}" << 'CSV'
# This is a comment

test_case,a description
CSV

    run bash "${SCRIPT}" -f "${csv}" -n
    assert_success
    assert_output --partial "Batch 001: case=test_case"
    # Only one batch entry (comment and blank line skipped)
    refute_output --partial "Batch 002"
}

@test "sync_output: batch mode skips header row" {
    stub_cloud_detection aws
    create_case_fixtures
    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    cat > "${csv}" << 'CSV'
case_name,description
test_case,a description
CSV

    run bash "${SCRIPT}" -f "${csv}" -n
    assert_success
    assert_output --partial "Batch 001: case=test_case"
    refute_output --partial "Batch 002"
}

@test "sync_output: batch mode run folder includes index" {
    stub_cloud_detection aws
    create_case_fixtures
    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    echo "test_case,batch index test" > "${csv}"

    run bash "${SCRIPT}" -f "${csv}" -n
    assert_success
    # The run folder should contain the batch index (001) between timestamp and UUID
    assert_output --regexp "Run Folder:.*-001-.*-cesm-"
}

@test "sync_output: batch mode forwards bucket flag" {
    stub_cloud_detection aws
    create_case_fixtures
    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    echo "test_case,bucket test" > "${csv}"

    run bash "${SCRIPT}" -f "${csv}" -b s3://custom-bucket -n
    assert_success
    assert_output --partial "s3://custom-bucket"
}

@test "sync_output: batch mode full run with stubs" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    echo "test_case,full batch run" > "${csv}"

    run bash "${SCRIPT}" -f "${csv}"
    assert_success
    assert_output --partial "[BATCH] test_case: SUCCESS"
    assert_output --partial "Batch complete"
}

@test "sync_output: batch mode reports failure for missing case" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    cat > "${csv}" << 'CSV'
test_case,good case
nonexistent_case,bad case
CSV

    run bash "${SCRIPT}" -f "${csv}"
    assert_failure
    assert_output --partial "[BATCH] test_case: SUCCESS"
    assert_output --partial "[BATCH] nonexistent_case: FAILED"
}

@test "sync_output: batch mode shares timestamp across cases" {
    stub_cloud_detection aws
    create_case_fixtures

    # Create second case
    local case2="${CESM_DATA_ROOT}/cases/second_case"
    mkdir -p "${case2}/timing"
    echo '<file id="env_case"/>' > "${case2}/env_case.xml"
    cat > "${case2}/env_run.xml" << 'XML'
<file>
  <entry id="STOP_OPTION" value="ndays"/>
  <entry id="STOP_N" value="3"/>
</file>
XML
    touch "${case2}/case.submit"
    echo "create_newcase --case second_case --compset X --res f19_g17" > "${case2}/README.case"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5/output/second_case"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5/archive/second_case"

    local csv="${BATS_TEST_TMPDIR}/cases.csv"
    cat > "${csv}" << 'CSV'
test_case,first
second_case,second
CSV

    run bash "${SCRIPT}" -f "${csv}" -n
    assert_success
    # Extract the shared timestamp from the batch header
    local batch_ts
    batch_ts=$(echo "$output" | grep "^Batch timestamp:" | sed 's/Batch timestamp: //')
    [ -n "${batch_ts}" ]
    # Both run folders should start with the same timestamp
    local folder_lines
    folder_lines=$(echo "$output" | grep "^Run Folder:")
    local count
    count=$(echo "$folder_lines" | grep -c "${batch_ts}")
    [ "$count" -eq 2 ]
}

# ---------------------------------------------------------------------------
# --verify tests
# ---------------------------------------------------------------------------

@test "sync_output: --verify shows no cases when dir is empty" {
    stub_cloud_detection aws
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    mkdir -p "${CESM_DATA_ROOT}/cases"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5"
    run bash "${SCRIPT}" --verify
    assert_success
    assert_output --partial "No cases found"
}

@test "sync_output: --verify shows unsynced case" {
    stub_cloud_detection aws
    create_case_fixtures
    run bash "${SCRIPT}" --verify
    assert_success
    assert_output --partial "test_case"
    assert_output --partial "no"
    assert_output --partial "0 of 1"
}

@test "sync_output: --verify shows synced case" {
    stub_cloud_detection aws
    create_case_fixtures

    # Create a sync metadata file
    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [
    {
      "run_folder": "20260415-abc123-cesm-test",
      "dest": "s3://bucket/output/runs/20260415-abc123-cesm-test",
      "bucket": "s3://bucket",
      "timestamp": "2026-04-15T14:30:00Z",
      "description": "test run"
    }
  ]
}
JSON

    run bash "${SCRIPT}" --verify
    assert_success
    assert_output --partial "test_case"
    assert_output --partial "YES"
    assert_output --partial "2026-04-15T14:30:00"
    assert_output --partial "1 of 1"
}

@test "sync_output: --verify shows multiple cases with mixed status" {
    stub_cloud_detection aws
    create_case_fixtures

    # Create a second case (unsynced)
    local case2="${CESM_DATA_ROOT}/cases/unsynced_case"
    mkdir -p "${case2}/timing"
    echo '<file id="env_case"/>' > "${case2}/env_case.xml"

    # Mark first case as synced
    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [{"dest": "s3://b/runs/test", "timestamp": "2026-04-15T10:00:00Z"}]
}
JSON

    run bash "${SCRIPT}" --verify
    assert_success
    assert_output --partial "test_case"
    assert_output --partial "YES"
    assert_output --partial "unsynced_case"
    assert_output --partial "1 of 2"
}

@test "sync_output: --verify shows help text" {
    stub_cloud_detection aws
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "--verify"
    assert_output --partial "--cleanup"
}

# ---------------------------------------------------------------------------
# --verify --json tests (machine-readable, consumed by cluster-teardown-check)
# ---------------------------------------------------------------------------

@test "sync_output: --verify --json emits [] when no cases" {
    stub_cloud_detection aws
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    mkdir -p "${CESM_DATA_ROOT}/cases" "${CESM_DATA_ROOT}/CESM2.1.5"
    run bash "${SCRIPT}" --verify --json
    assert_success
    assert_output "[]"
}

@test "sync_output: --verify --json emits [] when the cases dir is missing" {
    stub_cloud_detection aws
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5"   # no cases/ (fresh cluster)
    run bash "${SCRIPT}" --verify --json
    assert_success
    assert_output "[]"
}

@test "sync_output: --verify --json stays valid for a case name with a quote" {
    stub_cloud_detection aws
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    mkdir -p "${CESM_DATA_ROOT}/cases/odd\"name" "${CESM_DATA_ROOT}/CESM2.1.5"
    run bash "${SCRIPT}" --verify --json
    assert_success
    run python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d == [d[0]] and d[0]["case"] == "odd\"name" and d[0]["synced"] is False, d
print("OK")
' "$output"
    assert_output "OK"
}

@test "sync_output: --verify --json marks unsynced case synced=false" {
    stub_cloud_detection aws
    create_case_fixtures
    run bash "${SCRIPT}" --verify --json
    assert_success
    # Single JSON line, no human table headers.
    refute_output --partial "CASE"
    refute_output --partial "of 1 case"
    run python3 -c "
import json
d = json.loads('''${output}''')
assert len(d) == 1
assert d[0]['case'] == 'test_case'
assert d[0]['synced'] is False
print('OK')
"
    assert_output "OK"
}

@test "sync_output: --verify --json marks synced case synced=true" {
    stub_cloud_detection aws
    create_case_fixtures
    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [{"dest": "s3://b/runs/test", "timestamp": "2026-04-15T14:30:00Z"}]
}
JSON
    run bash "${SCRIPT}" --verify --json
    assert_success
    run python3 -c "
import json
d = json.loads('''${output}''')
assert d[0]['case'] == 'test_case'
assert d[0]['synced'] is True
assert d[0]['last_sync'].startswith('2026-04-15')
print('OK')
"
    assert_output "OK"
}

@test "sync_output: --verify --json valid with multiple mixed cases" {
    stub_cloud_detection aws
    create_case_fixtures
    local case2="${CESM_DATA_ROOT}/cases/unsynced_case"
    mkdir -p "${case2}/timing"
    echo '<file id="env_case"/>' > "${case2}/env_case.xml"
    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [{"dest": "s3://b/runs/test", "timestamp": "2026-04-15T10:00:00Z"}]
}
JSON
    run bash "${SCRIPT}" --verify --json
    assert_success
    run python3 -c "
import json
d = json.loads('''${output}''')
by = {c['case']: c['synced'] for c in d}
assert by['test_case'] is True
assert by['unsynced_case'] is False
print('OK')
"
    assert_output "OK"
}

# ---------------------------------------------------------------------------
# --cleanup tests
# ---------------------------------------------------------------------------

@test "sync_output: --cleanup shows no synced cases message" {
    stub_cloud_detection aws
    create_case_fixtures
    # No sync metadata — nothing to clean
    run bash "${SCRIPT}" --cleanup
    assert_success
    assert_output --partial "No synced cases to clean up"
}

@test "sync_output: --cleanup skips when user declines" {
    stub_cloud_detection aws
    create_case_fixtures

    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [{"dest": "s3://b/runs/test", "timestamp": "2026-04-15T10:00:00Z"}]
}
JSON

    # Answer 'n' to cleanup prompt, then 'n' to confirm
    run bash "${SCRIPT}" --cleanup <<< "n"
    assert_success
    assert_output --partial "Nothing to clean"
    # Output dir should still exist
    [ -d "${CESM_DATA_ROOT}/CESM2.1.5/output/test_case" ]
}

@test "sync_output: --cleanup removes output and archive on confirm" {
    stub_cloud_detection aws
    create_case_fixtures

    # Add some data to output and archive
    echo "data" > "${CESM_DATA_ROOT}/CESM2.1.5/output/test_case/file.nc"
    echo "data" > "${CESM_DATA_ROOT}/CESM2.1.5/archive/test_case/file.nc"

    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [{"dest": "s3://b/runs/test", "timestamp": "2026-04-15T10:00:00Z"}]
}
JSON

    # 'y' for case prompt, 'y' for confirm (read -n 1 consumes one char each)
    echo "yy" | bash "${SCRIPT}" --cleanup
    assert [ ! -d "${CESM_DATA_ROOT}/CESM2.1.5/output/test_case" ]
    assert [ ! -d "${CESM_DATA_ROOT}/CESM2.1.5/archive/test_case" ]
    # Case dir should still exist (no --include-cases)
    assert [ -d "${CESM_DATA_ROOT}/cases/test_case" ]
}

@test "sync_output: --cleanup --include-cases also removes case and build dirs" {
    stub_cloud_detection aws
    create_case_fixtures
    mkdir -p "${CESM_DATA_ROOT}/CESM2.1.5/bld_cases/test_case"

    cat > "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" << 'JSON'
{
  "syncs": [{"dest": "s3://b/runs/test", "timestamp": "2026-04-15T10:00:00Z"}]
}
JSON

    echo "yy" | bash "${SCRIPT}" --cleanup --include-cases
    assert [ ! -d "${CESM_DATA_ROOT}/CESM2.1.5/output/test_case" ]
    assert [ ! -d "${CESM_DATA_ROOT}/CESM2.1.5/archive/test_case" ]
    assert [ ! -d "${CESM_DATA_ROOT}/CESM2.1.5/bld_cases/test_case" ]
    assert [ ! -d "${CESM_DATA_ROOT}/cases/test_case" ]
}

# ---------------------------------------------------------------------------
# Local sync metadata tests
# ---------------------------------------------------------------------------

@test "sync_output: full run creates .cesm-sync.json in case dir" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    run bash "${SCRIPT}" -c test_case -d "metadata test"
    assert_success
    assert [ -f "${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json" ]
}

@test "sync_output: .cesm-sync.json contains run folder and dest" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    bash "${SCRIPT}" -c test_case -d "metadata content test"
    local sync_file="${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json"
    assert [ -f "$sync_file" ]
    run python3 -c "
import json
with open('${sync_file}') as f:
    d = json.load(f)
assert 'syncs' in d
assert len(d['syncs']) == 1
s = d['syncs'][0]
assert 'run_folder' in s
assert 'dest' in s
assert 'timestamp' in s
assert 'description' in s
assert s['description'] == 'metadata content test'
print('OK')
"
    assert_success
    assert_output "OK"
}

@test "sync_output: multiple syncs append to .cesm-sync.json" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    bash "${SCRIPT}" -c test_case -d "first sync"
    bash "${SCRIPT}" -c test_case -d "second sync"
    local sync_file="${CESM_DATA_ROOT}/cases/test_case/.cesm-sync.json"
    run python3 -c "
import json
with open('${sync_file}') as f:
    d = json.load(f)
assert len(d['syncs']) == 2
assert d['syncs'][0]['description'] == 'first sync'
assert d['syncs'][1]['description'] == 'second sync'
print('OK')
"
    assert_success
    assert_output "OK"
}

# ---------------------------------------------------------------------------
# Input-data write-back cache (sync-input --upload trigger)
# ---------------------------------------------------------------------------

_stub_sync_input() {
    cat > "${BATS_TEST_TMPDIR}/bin/sync-input" <<'STUB'
#!/bin/bash
echo "sync-input $*" >> "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
STUB
    chmod +x "${BATS_TEST_TMPDIR}/bin/sync-input"
}

@test "sync_output: caches input data to the bucket after a successful sync" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    mkdir -p "${CESM_DATA_ROOT}/inputdata"
    _stub_sync_input
    run bash "${SCRIPT}" -c test_case -d "input cache test"
    assert_success
    run grep -- "sync-input --upload" "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    assert_success
}

@test "sync_output: --no-cache-input skips the input cache" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    mkdir -p "${CESM_DATA_ROOT}/inputdata"
    _stub_sync_input
    run bash "${SCRIPT}" -c test_case -d "no cache" --no-cache-input
    assert_success
    run grep -- "sync-input" "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    assert_failure
}

@test "sync_output: --dry-run does not cache input" {
    stub_cloud_detection aws
    stub_cloud_clis
    create_case_fixtures
    mkdir -p "${CESM_DATA_ROOT}/inputdata"
    _stub_sync_input
    run bash "${SCRIPT}" -c test_case -d "dry" -n
    assert_success
    run grep -- "sync-input" "${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    assert_failure
}
