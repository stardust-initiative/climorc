#!/usr/bin/env bats

# Tests for shared/scripts/apply-cesm-mods — env var override and overlay
# behavior. The script body lives standalone at shared/scripts/apply-cesm-mods; the
# cesm-helpers Ansible role installs it to /usr/local/bin/apply-cesm-mods.

setup() {
    load helpers
    INSTALLED_SCRIPT="${REPO_ROOT}/shared/scripts/apply-cesm-mods"
    # The CAM verify+restore step apply-cesm-mods delegates to (shared with
    # restore-cam). Restore implementation details are asserted against this.
    RESTORE_LIB="${REPO_ROOT}/shared/scripts/lib_cam_restore.sh"
}

# ---------------------------------------------------------------------------
# Default repo (REPO_SPEC)
# ---------------------------------------------------------------------------

@test "REPO_SPEC default composes from GH_ORG when CESM_MODS_REPO is unset" {
    # The installed script defaults the repo to <GH_ORG>/cesm-mods (no org hardcoded).
    run grep 'CESM_MODS_REPO:-' "${INSTALLED_SCRIPT}"
    assert_success
    assert_output --partial '${GH_ORG}/cesm-mods.git'
}

@test "REPO_SPEC uses CESM_MODS_REPO when set at runtime" {
    # Extract the GH_ORG + REPO_SPEC assignments and evaluate them with the env var set
    result=$(CESM_MODS_REPO="git@github.com:other-org/other-mods.git" bash -c '
        eval "$(grep -E "^(GH_ORG|REPO_SPEC)=" "'"${INSTALLED_SCRIPT}"'")"
        echo "$REPO_SPEC"
    ')
    [ "$result" = "git@github.com:other-org/other-mods.git" ]
}

@test "REPO_SPEC falls back to <org>/cesm-mods when CESM_MODS_REPO is empty" {
    result=$(CESM_MODS_REPO="" bash -c '
        eval "$(grep -E "^(GH_ORG|REPO_SPEC)=" "'"${INSTALLED_SCRIPT}"'")"
        echo "$REPO_SPEC"
    ')
    [ "$result" = "git@github.com:myorg/cesm-mods.git" ]
}

@test "GH_ORG is overridable via CESM_MODS_GH_ORG" {
    result=$(CESM_MODS_GH_ORG="git@github.com:acme" bash -c '
        eval "$(grep -E "^(GH_ORG|REPO_SPEC)=" "'"${INSTALLED_SCRIPT}"'")"
        echo "$REPO_SPEC"
    ')
    [ "$result" = "git@github.com:acme/cesm-mods.git" ]
}

# ---------------------------------------------------------------------------
# Secret defaults (full precedence is exercised end to end in
# apply_cesm_mods_repo.bats)
# ---------------------------------------------------------------------------

@test "built-in fallback secret is cesm-github-deploy-key" {
    run grep '^FALLBACK_SECRET=' "${INSTALLED_SCRIPT}"
    assert_success
    assert_output --partial 'cesm-github-deploy-key'
}

@test "a hand-set CESM_MODS_SECRET is taken as the explicit override" {
    result=$(CESM_MODS_SECRET="my-custom-secret" bash -c '
        eval "$(grep "^SECRET_OVERRIDE=" "'"${INSTALLED_SCRIPT}"'")"
        echo "$SECRET_OVERRIDE"
    ')
    [ "$result" = "my-custom-secret" ]
}

@test "an empty CESM_MODS_SECRET is no override" {
    result=$(CESM_MODS_SECRET="" bash -c '
        eval "$(grep "^SECRET_OVERRIDE=" "'"${INSTALLED_SCRIPT}"'")"
        echo "$SECRET_OVERRIDE"
    ')
    [ "$result" = "" ]
}

# ---------------------------------------------------------------------------
# Help output
# ---------------------------------------------------------------------------

@test "help output includes Environment variables section" {
    run grep -A5 'Environment variables:' "${INSTALLED_SCRIPT}"
    assert_success
    assert_output --partial 'CESM_MODS_REPO'
    assert_output --partial 'CESM_MODS_SECRET'
}

# ---------------------------------------------------------------------------
# Clone message
# ---------------------------------------------------------------------------

@test "clone message uses generic wording" {
    run grep 'Cloning mods repository' "${INSTALLED_SCRIPT}"
    assert_success
}

# ---------------------------------------------------------------------------
# Convention-based overlay structure
# ---------------------------------------------------------------------------

@test "apply logic uses src/cam overlay instead of hardcoded src/bld" {
    run grep 'src/cam' "${INSTALLED_SCRIPT}"
    assert_success
    # Should NOT reference old hardcoded paths
    run grep 'src/bld' "${INSTALLED_SCRIPT}"
    assert_failure
}

@test "apply logic uses src/case overlay instead of hardcoded src/SourceMods" {
    run grep 'src/case' "${INSTALLED_SCRIPT}"
    assert_success
    # Should NOT reference old hardcoded src/SourceMods
    run grep 'src/SourceMods' "${INSTALLED_SCRIPT}"
    assert_failure
}

@test "apply logic does not hardcode src/chemistry" {
    run grep 'src/chemistry' "${INSTALLED_SCRIPT}"
    assert_failure
}

@test "apply logic restores CAM from snapshot before overlay" {
    run grep 'cam-stock-snapshot.tar.gz' "${INSTALLED_SCRIPT}"
    assert_success
    # ...by delegating to the shared restore helper (not an inline copy).
    run grep 'cam_restore_from_snapshot' "${INSTALLED_SCRIPT}"
    assert_success
}

@test "snapshot restore tar uses --no-overwrite-dir to avoid EPERM on shared dirs" {
    # Without this flag, tar tries to chmod/utime existing directories at the
    # end of extraction. On GCP the shared CAM dirs are root-owned, so non-root
    # users get 'Operation not permitted' and tar exits 2 even though file
    # contents extract fine. See issue #72. (Restore lives in the shared helper.)
    run grep -- '--no-overwrite-dir' "${RESTORE_LIB}"
    assert_success
}

@test "snapshot restore failure message does not blame corruption when checksum verified" {
    # If we got past the checksum check and tar still failed, the tarball is
    # intact — the problem is permissions or filesystem, not corruption.
    run grep 'Snapshot checksum verified above' "${RESTORE_LIB}"
    assert_success
}

# ---------------------------------------------------------------------------
# Repo flag (-r) and shorthand resolution
# ---------------------------------------------------------------------------

@test "help output documents -r/--repo flag" {
    run grep '\-r, --repo' "${INSTALLED_SCRIPT}"
    assert_success
}

@test "no org-specific mods repo is hardcoded" {
    # Org repos are configured through CESM_MODS_ALIASES, never named in code.
    # Only placeholder GitHub orgs (myorg, org, <org>) may appear in executable lines.
    run bash -c "grep -nE '^[^#]*git@github\.com:' '${INSTALLED_SCRIPT}' | grep -vE 'git@github.com:(myorg|org|<org>)(/|\}|\))'"
    assert_failure
}

@test "repo shorthands come from CESM_MODS_ALIASES, not a hardcoded case block" {
    run grep 'CESM_MODS_ALIASES' "${INSTALLED_SCRIPT}"
    assert_success
    run grep -nE '^[[:space:]]*#?[[:space:]]*case "\$REPO_URL" in' "${INSTALLED_SCRIPT}"
    assert_failure
}

@test "help documents -s/--secret" {
    run grep -- '-s, --secret' "${INSTALLED_SCRIPT}"
    assert_success
}

@test "re-clones when repo URL changes" {
    run grep 'Re-cloning' "${INSTALLED_SCRIPT}"
    assert_success
}

# ---------------------------------------------------------------------------
# Ref checkout (-b) must support a branch, tag, OR commit SHA
# ---------------------------------------------------------------------------

@test "clone path does not use 'git clone -b' (which rejects raw commit SHAs)" {
    # 'git clone -b <ref>' only accepts a branch or tag name; a commit SHA
    # fails with "Remote branch <sha> not found in upstream origin". The clone
    # path must clone the default branch then 'git checkout' the requested ref.
    run grep -- 'git clone -b "$BRANCH"' "${INSTALLED_SCRIPT}"
    assert_failure
}

@test "clone_repo helper clones then checks out the requested ref" {
    run grep -A3 'clone_repo()' "${INSTALLED_SCRIPT}"
    assert_success
    assert_output --partial 'local dest="${1:-$MODS_DIR}"'
    assert_output --partial 'git clone "$REPO_URL" "$dest"'
    assert_output --partial 'git -C "$dest" checkout "$BRANCH"'
}

@test "both clone sites use the clone_repo helper" {
    run grep -cE '^[[:space:]]+clone_repo( "\$NEW_CLONE")?$' "${INSTALLED_SCRIPT}"
    assert_success
    [ "${output}" -eq 2 ]
}

@test "help documents -b accepting a commit SHA or tag" {
    run grep -- '-b, --branch' "${INSTALLED_SCRIPT}"
    assert_success
    assert_output --partial 'commit SHA'
}
