#!/usr/bin/env bats

# Tests for shared/scripts/sync_input.sh — focus on the bidirectional sync:
# default download (bucket -> local) and --upload (local -> bucket), which is
# what sync-cesm-data calls to cache a run's input data.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/sync_input.sh"
    stub_cloud_clis
    CLI_LOG="${BATS_TEST_TMPDIR}/bin/cli_calls.log"
    # Skip cloud detection; drive it explicitly.
    export CESM_DATA_ROOT="${BATS_TEST_TMPDIR}/cesm"
    export CESM_INPUT_ROOT="${CESM_DATA_ROOT}/inputdata"
    mkdir -p "${CESM_INPUT_ROOT}" "${CESM_DATA_ROOT}/logs"
}

# ---------------------------------------------------------------------------
# Help
# ---------------------------------------------------------------------------

@test "sync_input: --help documents the --upload mode" {
    CLOUD_PROVIDER=gcp run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "--upload"
}

@test "sync_input: errors when no input bucket is configured" {
    # No CESM_INPUT_BUCKET and no -b: must fail loudly, not guess a default.
    unset CESM_INPUT_BUCKET
    CLOUD_PROVIDER=gcp run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "No input bucket configured"
}

@test "sync_input: -b provides the bucket when CESM_INPUT_BUCKET is unset" {
    unset CESM_INPUT_BUCKET
    CLOUD_PROVIDER=gcp run bash "${SCRIPT}" -b gs://flag-bkt/input --upload
    assert_success
    run grep -- "gs://flag-bkt/input" "${CLI_LOG}"
    assert_success
}

# ---------------------------------------------------------------------------
# Upload direction (local -> bucket)
# ---------------------------------------------------------------------------

@test "sync_input: --upload pushes local -> bucket (GCP, additive)" {
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}" --upload
    assert_success
    # rsync source is the LOCAL path, destination is the bucket; no --delete.
    run cat "${CLI_LOG}"
    assert_output --partial "gsutil -m rsync -r -x .*/$ ${CESM_INPUT_ROOT}/ gs://test-bkt/input/"
    run grep -- "--delete" "${CLI_LOG}"
    assert_failure
}

@test "sync_input: --upload pushes local -> bucket (AWS)" {
    CESM_INPUT_BUCKET="s3://test-bkt/cesm-input" CLOUD_PROVIDER=aws \
        run bash "${SCRIPT}" --upload
    assert_success
    run cat "${CLI_LOG}"
    assert_output --partial "aws s3 sync ${CESM_INPUT_ROOT}/ s3://test-bkt/cesm-input/"
}

# ---------------------------------------------------------------------------
# Download direction (bucket -> local) — the default
# ---------------------------------------------------------------------------

@test "sync_input: default mode pulls bucket -> local (GCP)" {
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_success
    run cat "${CLI_LOG}"
    assert_output --partial "gsutil -m rsync -r -x .*/$ gs://test-bkt/input/ ${CESM_INPUT_ROOT}/"
}

@test "sync_input: download skips when local data already exists (no --force)" {
    mkdir -p "${CESM_INPUT_ROOT}/atm"
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_success
    assert_output --partial "already contains data"
    # No rsync should have run.
    run grep -- "rsync" "${CLI_LOG}"
    assert_failure
}

@test "sync_input: --upload runs even when local data already exists" {
    mkdir -p "${CESM_INPUT_ROOT}/atm"
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}" --upload
    assert_success
    run cat "${CLI_LOG}"
    assert_output --partial "gsutil -m rsync -r -x .*/$ ${CESM_INPUT_ROOT}/ gs://test-bkt/input/"
}

# ---------------------------------------------------------------------------
# Exit status — callers script around this, so it has to mean what it says
# ---------------------------------------------------------------------------

@test "sync_input: skips zero-byte directory placeholders" {
    # A bucket-root placeholder object cannot be written to a local filesystem, so
    # gsutil counted it as a failed copy and exited 1 on an otherwise complete
    # sync — the "1 file failed (known, harmless)" in the runbooks.
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_success
    run cat "${CLI_LOG}"
    assert_output --partial -- "-x .*/$"
}

@test "sync_input: the prefix-root placeholder does not fail the sync" {
    # -x '.*/$' cannot exclude the placeholder at the source prefix root: its name
    # relative to that root is empty, so gsutil still tries to write it to the
    # destination directory and exits 1 with the data fully transferred, so every
    # download would report "Sync failed with status 1".
    GSUTIL_EXIT=1 \
    GSUTIL_STDOUT="InvalidUrlError: Invalid destination path: /shared/cesm/inputdata/
CommandException: 1 files/objects could not be copied/removed." \
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_success
    assert_output --partial "Sync Complete"
    assert_output --partial "Skipped 1 directory placeholder object(s)"
}

@test "sync_input: a failure alongside a placeholder still fails" {
    # Two failures but only one placeholder — something real broke, so the status
    # must survive. Guards against the reconciliation swallowing genuine errors.
    GSUTIL_EXIT=1 \
    GSUTIL_STDOUT="InvalidUrlError: Invalid destination path: /shared/cesm/inputdata/
AccessDeniedError: 403 does-not-matter
CommandException: 2 files/objects could not be copied/removed." \
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "Sync failed with status 1"
}

@test "sync_input: a real transfer failure is reported and exits non-zero" {
    # Regression: `set -e` aborted at the pipeline before the status was read, so
    # the failure branch was unreachable and $? could only ever be 0.
    GSUTIL_EXIT=1 CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_failure
    assert_output --partial "Sync failed with status 1"
}

@test "sync_input: an unchmoddable tree does not fail the sync" {
    # Regression: the post-sync `chmod -R a+rwX` ran without `|| true`, and only the
    # OWNER of a file may chmod it. /shared/cesm/inputdata is owned by `ubuntu`, and
    # under OS Login every scientist is their own POSIX user -- so sync-input exited 1
    # for all of them, after a fully successful transfer, with "Operation not
    # permitted" as the only clue. The access it reached for is already granted by the
    # POSIX default ACLs on /shared/cesm (#95/#120).
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    cat > "${BATS_TEST_TMPDIR}/bin/chmod" <<'STUB'
#!/usr/bin/env bash
echo "chmod: changing permissions of '$*': Operation not permitted" >&2
exit 1
STUB
    chmod +x "${BATS_TEST_TMPDIR}/bin/chmod"

    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" \
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_success
    assert_output --partial "Sync Complete"
}

@test "sync_input: a chmod failure is not printed as a scary error" {
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    cat > "${BATS_TEST_TMPDIR}/bin/chmod" <<'STUB'
#!/usr/bin/env bash
echo "chmod: changing permissions of '$*': Operation not permitted" >&2
exit 1
STUB
    chmod +x "${BATS_TEST_TMPDIR}/bin/chmod"

    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" \
    CESM_INPUT_BUCKET="gs://test-bkt/input" CLOUD_PROVIDER=gcp \
        run bash "${SCRIPT}"
    assert_success
    refute_output --partial "Operation not permitted"
}
