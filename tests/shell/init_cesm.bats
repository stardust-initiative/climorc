#!/usr/bin/env bats

# Guardrails for shared/scripts/init_cesm.sh — the only script baked into the
# image and the boot orchestrator. It can't be run in bats (it mounts /shared,
# installs CESM, execs to /var/log), so these assert the structural invariants
# of the PURE-STUB boot. The pre-Ansible legacy bootstrap (script-mirror
# download + checksum verify + inline host config) was removed in #94; these
# tests lock in that it stays gone and that the stub still installs CESM.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/init_cesm.sh"
}

@test "init_cesm: parses (bash -n)" {
    run bash -n "${SCRIPT}"
    assert_success
}

@test "init_cesm: no legacy bootstrap gate remains (#94)" {
    run grep -E "CESM_LEGACY_BOOTSTRAP" "${SCRIPT}"
    assert_failure
}

@test "init_cesm: no script-mirror download remains (#94)" {
    # Neither the S3 nor GCS bulk script download from the retired scripts/ mirror.
    run grep -E 'SCRIPTS_URL|s3 cp .*scripts|gsutil -m cp .*scripts' "${SCRIPT}"
    assert_failure
}

@test "init_cesm: no checksum-secret verification remains (#94)" {
    run grep -E "secretsmanager get-secret-value|secrets versions access|sha256sum --check|SECRET_NAME" "${SCRIPT}"
    assert_failure
}

@test "init_cesm: no fallback bucket or region (issue #152)" {
    # The bucket is the deployment's argument and the region the instance's own;
    # a built-in fallback would name somebody's bucket or region.
    run grep -E 'model-data-|cesm-data|xx-north-1|xx-west1|xx-east1' "${SCRIPT}"
    assert_failure
    run grep -E 'imds_get placement/region' "${SCRIPT}"
    assert_success
}

@test "init_cesm: stub mode stages the baked setup_cesm.sh" {
    run grep -E 'install -m 755 .*/opt/cesm/setup/setup_cesm.sh' "${SCRIPT}"
    assert_success
}

@test "init_cesm: stub mode installs CESM (setup_cesm.sh is invoked)" {
    run grep -E '\$\{SCRIPTS_DIR\}/setup_cesm.sh' "${SCRIPT}"
    assert_success
}

@test "init_cesm: the CESM install step is present and unconditional" {
    run grep -E 'Install CESM \(idempotent\)' "${SCRIPT}"
    assert_success
}

# --- multi-user shared-dir permissions (issue #95) ---

@test "init_cesm: shared working dirs get a default ACL for multi-user write" {
    run grep -E 'setfacl -d -m .* "\$\{_dir\}"' "${SCRIPT}"
    assert_success
}

@test "init_cesm: shared working dirs are sticky + world-writable (1777)" {
    run grep -E 'chmod 1777 "\$\{_dir\}"' "${SCRIPT}"
    assert_success
}

@test "init_cesm: missing setfacl degrades gracefully (warns, does not abort)" {
    run grep -E "command -v setfacl" "${SCRIPT}"
    assert_success
}

# --- fail loudly on an incomplete CESM install (#138 / #141) ---

@test "init_cesm: writes a sentinel when setup_cesm.sh fails" {
    run grep -E "CESM_INSTALL_FAILED" "${SCRIPT}"
    assert_success
    run grep -E "CESM_SETUP_FAILED=1" "${SCRIPT}"
    assert_success
}

@test "init_cesm: 'complete' is gated behind success; failure is reported loudly" {
    # The failure gate that gates the 'complete!' message.
    run grep -E "CESM_SETUP_FAILED:-0" "${SCRIPT}"
    assert_success
    run grep -E "initialization FAILED" "${SCRIPT}"
    assert_success
}

@test "stages setup_cesm.sh owned by the CESM user (AWS runs it as that user; its chown -R cannot take a root file)" {
    run grep -E 'install -m 755 -o "\$\{CESM_USER\}" -g "\$\{CESM_USER\}" /opt/cesm/setup/setup_cesm.sh' "${SCRIPT}"
    assert_success
}

@test "every AWS metadata read goes through imds_get (IMDSv2-only instances; fresh token per read)" {
    run grep -E 'imds_get iam/security-credentials/' "${SCRIPT}"
    assert_success
    # No direct meta-data read besides the cloud-detection probe.
    run grep -cE 'latest/meta-data/[a-z]' "${SCRIPT}"
    assert_output "0"
}

@test "an incomplete CESM install leaves the sentinel but does not fail the node (AWS behaves like GCP)" {
    # On AWS a non-zero OnNodeConfigured rolls back the whole cluster, logs included.
    run grep -nE '^\s*exit 1\s*$' "${SCRIPT}"
    assert_failure
    run bash -c "awk '/CESM_SETUP_FAILED:-0/,/^fi/' '${SCRIPT}' | grep -cE '^\s*exit 0'"
    assert_output "1"
}
