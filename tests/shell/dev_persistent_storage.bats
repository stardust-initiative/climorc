#!/usr/bin/env bats

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/aws/terraform/cesm-hpc/dev_persistent_storage.sh"

    # Deployment dir with a minimal terraform.tfvars
    DEPLOY="${BATS_TEST_TMPDIR}/deploy"
    mkdir -p "${DEPLOY}"
    cat > "${DEPLOY}/terraform.tfvars" << 'EOF'
aws_region     = "xx-north-1"
s3_data_bucket = "acme-model-data-delta-dev"
EOF

    BIN="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${BIN}"
    CALLS="${BATS_TEST_TMPDIR}/calls.log"
    export CALLS

    # --- terraform mock: `state list` echoes $TF_STATE_LIST_FILE contents;
    #     state rm / import are logged. ---
    cat > "${BIN}/terraform" << 'STUB'
#!/bin/bash
args=("$@"); shift  # drop -chdir=...
case "$1" in
  state)
    if [ "$2" = "list" ]; then
      [ -n "${TF_STATE_LIST_FILE:-}" ] && [ -f "${TF_STATE_LIST_FILE}" ] && cat "${TF_STATE_LIST_FILE}"
    elif [ "$2" = "rm" ]; then
      echo "RM ${3}" >> "${CALLS}"
    fi
    ;;
  import) echo "IMPORT ${*: -2}" >> "${CALLS}" ;;
esac
exit 0
STUB
    chmod +x "${BIN}/terraform"

    # --- aws mock ---
    #   head-bucket : exit 255 if BUCKET_MISSING
    cat > "${BIN}/aws" << 'STUB'
#!/bin/bash
echo "aws $*" >> "${CALLS}"
case "$*" in
  *"s3api head-bucket"*) [ -n "${BUCKET_MISSING:-}" ] && exit 255 ;;
esac
exit 0
STUB
    chmod +x "${BIN}/aws"

    export PATH="${BIN}:${PATH}"
    STORAGE="module.cluster.module.storage"
}

state_with_storage() {
    cat > "${BATS_TEST_TMPDIR}/state.txt" << EOF
module.cluster.module.networking.aws_vpc.main
${STORAGE}.aws_s3_bucket.cesm_data[0]
${STORAGE}.aws_s3_bucket_versioning.cesm_data[0]
${STORAGE}.aws_s3_object.cesm_init_script[0]
module.cluster.module.iam.aws_iam_policy.cesm_s3
EOF
    export TF_STATE_LIST_FILE="${BATS_TEST_TMPDIR}/state.txt"
}

@test "rejects unknown action" {
    run bash "${SCRIPT}" frobnicate "${DEPLOY}"
    assert_failure
    assert_output --partial "unknown action"
}

@test "fails when terraform.tfvars is missing" {
    run bash "${SCRIPT}" detach "${BATS_TEST_TMPDIR}/nope"
    assert_failure
    assert_output --partial "not found"
}

@test "detach removes only module.storage resources from state" {
    state_with_storage
    run bash "${SCRIPT}" detach "${DEPLOY}"
    assert_success
    # All 3 storage resources removed
    assert_equal "$(grep -c '^RM ' "${CALLS}")" "3"
    grep -q "RM ${STORAGE}.aws_s3_bucket.cesm_data\[0\]" "${CALLS}"
    grep -q "RM ${STORAGE}.aws_s3_object.cesm_init_script\[0\]" "${CALLS}"
    # Non-storage resources are NOT touched
    run grep -qE 'aws_vpc.main|iam.aws_iam_policy' "${CALLS}"
    assert_failure
}

@test "detach is a no-op when no storage resources are in state" {
    export TF_STATE_LIST_FILE="${BATS_TEST_TMPDIR}/empty.txt"
    : > "${BATS_TEST_TMPDIR}/empty.txt"
    run bash "${SCRIPT}" detach "${DEPLOY}"
    assert_success
    assert_output --partial "nothing to preserve"
    if [ -f "${CALLS}" ]; then
        run grep -q '^RM ' "${CALLS}"
        assert_failure
    fi
}

@test "reattach imports the bucket when it exists and is absent from state" {
    export TF_STATE_LIST_FILE="${BATS_TEST_TMPDIR}/empty.txt"
    : > "${BATS_TEST_TMPDIR}/empty.txt"
    run bash "${SCRIPT}" reattach "${DEPLOY}"
    assert_success
    grep -q "IMPORT ${STORAGE}.aws_s3_bucket.cesm_data\[0\] acme-model-data-delta-dev" "${CALLS}"
}

@test "reattach skips import when the bucket is already in state" {
    state_with_storage
    run bash "${SCRIPT}" reattach "${DEPLOY}"
    assert_success
    assert_output --partial "already in state"
    run grep -q '^IMPORT ' "${CALLS}"
    assert_failure
}

@test "reattach skips bucket import when bucket does not exist in AWS" {
    export TF_STATE_LIST_FILE="${BATS_TEST_TMPDIR}/empty.txt"
    : > "${BATS_TEST_TMPDIR}/empty.txt"
    export BUCKET_MISSING=1
    run bash "${SCRIPT}" reattach "${DEPLOY}"
    assert_success
    assert_output --partial "apply will create it"
    run grep -q '^IMPORT ' "${CALLS}"
    assert_failure
}

@test "reattach asks AWS with the deployment's aws_profile when AWS_PROFILE is unset" {
    # climorc renders aws_profile from clusters.yaml and does not export AWS_PROFILE:
    # without the profile, head-bucket has no credentials and an existing bucket
    # reads as missing (then apply fails with BucketAlreadyOwnedByYou).
    echo 'aws_profile    = "acme"' >> "${DEPLOY}/terraform.tfvars"
    unset AWS_PROFILE
    export TF_STATE_LIST_FILE="${BATS_TEST_TMPDIR}/empty.txt"
    : > "${BATS_TEST_TMPDIR}/empty.txt"
    run bash "${SCRIPT}" reattach "${DEPLOY}"
    assert_success
    grep -q "s3api head-bucket --bucket acme-model-data-delta-dev --profile acme --region xx-north-1" "${CALLS}"
    grep -q "^IMPORT " "${CALLS}"
}

@test "reattach prefers AWS_PROFILE over the deployment's aws_profile" {
    echo 'aws_profile    = "acme"' >> "${DEPLOY}/terraform.tfvars"
    export AWS_PROFILE=other
    export TF_STATE_LIST_FILE="${BATS_TEST_TMPDIR}/empty.txt"
    : > "${BATS_TEST_TMPDIR}/empty.txt"
    run bash "${SCRIPT}" reattach "${DEPLOY}"
    assert_success
    grep -q "head-bucket --bucket acme-model-data-delta-dev --profile other " "${CALLS}"
}
