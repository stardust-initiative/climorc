#!/usr/bin/env bats

# Behavioural tests for apply-cesm-mods repo resolution: -r validation, repo
# aliases (CESM_MODS_ALIASES) and deploy-key secret precedence (#269).
#
# The script is run end to end against stubs: `curl` (cloud detection + GCP
# project id), `aws` / `gcloud` (the secret fetch — they log the secret name
# they were asked for), and REAL git cloning local repos. Git's
# url.<base>.insteadOf (via GIT_CONFIG_* env) maps git@github.com:myorg/... and
# https://github.com/myorg/... onto local repos, so the URLs the script sees and
# records as `origin` are the real-looking ones.
#
# After cloning, the script restores CAM from /shared/cesm (absent here) and
# prompts "Continue anyway?"; stdin answers "y", and with no src/cam or
# src/case in the test repos the overlay is a no-op, so a good run exits 0.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/apply-cesm-mods"

    STUB_BIN="${BATS_TEST_TMPDIR}/bin"
    REPOS="${BATS_TEST_TMPDIR}/repos"
    CASE_DIR="${BATS_TEST_TMPDIR}/case"
    CALLS="${BATS_TEST_TMPDIR}/secret-calls.log"
    mkdir -p "${STUB_BIN}" "${REPOS}" "${CASE_DIR}"
    touch "${CASE_DIR}/README.case" "${CALLS}"
    export CALLS

    # Not on GCP, not on AWS metadata -> "unknown" -> the AWS fetch path.
    cat > "${STUB_BIN}/curl" <<'EOF'
#!/bin/bash
exit 1
EOF
    cat > "${STUB_BIN}/aws" <<'EOF'
#!/bin/bash
while [ $# -gt 0 ]; do
    if [ "$1" = "--secret-id" ]; then echo "aws:$2" >> "$CALLS"; fi
    shift
done
echo "fake-private-key"
EOF
    cat > "${STUB_BIN}/gcloud" <<'EOF'
#!/bin/bash
for a in "$@"; do
    case "$a" in --secret=*) echo "gcp:${a#--secret=}" >> "$CALLS" ;; esac
done
echo "fake-private-key"
EOF
    chmod +x "${STUB_BIN}"/*
    export PATH="${STUB_BIN}:${PATH}"
    # Metadata is stubbed unreachable, so the region comes from the environment, as
    # it would for a hand-run outside EC2. (There is no fallback region.)
    export AWS_REGION="xx-north-1"

    # Hermetic git. Under a git hook (pre-commit runs this suite from one) git
    # exports GIT_DIR / GIT_INDEX_FILE etc. pointing at the REAL repo; left set,
    # the `git init` / `git add` below would rewrite that repo's config and
    # index (it flipped core.bare once). Drop them all, then no user/system
    # config, and map the fake org onto local repos.
    unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR \
        GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_NAMESPACE \
        GIT_EDITOR GIT_REFLOG_ACTION
    export GIT_CEILING_DIRECTORIES="${BATS_TEST_TMPDIR}"
    export HOME="${BATS_TEST_TMPDIR}/home"
    mkdir -p "${HOME}"
    export GIT_CONFIG_NOSYSTEM=1
    export GIT_CONFIG_COUNT=2
    export GIT_CONFIG_KEY_0="url.${REPOS}/.insteadOf"
    export GIT_CONFIG_VALUE_0="git@github.com:myorg/"
    export GIT_CONFIG_KEY_1="url.${REPOS}/.insteadOf"
    export GIT_CONFIG_VALUE_1="https://github.com/myorg/"

    make_repo cesm-mods.git
    make_repo extra-mods.git

    # Start every test from a clean slate of mods env vars.
    unset CESM_MODS_GH_ORG CESM_MODS_REPO CESM_MODS_SECRET \
        CESM_MODS_DEFAULT_SECRET CESM_MODS_ALIASES CESM_MODS_REF
    export CESM_MODS_REPO="git@github.com:myorg/cesm-mods.git"

    cd "${CASE_DIR}" || return 1
}

make_repo() {
    local dir="${REPOS}/$1"
    git init -q -b main "${dir}"
    echo "$1" > "${dir}/marker"
    git -C "${dir}" add marker
    git -C "${dir}" -c user.name=t -c user.email=t@example.com commit -q -m "init $1"
}

apply_mods() {
    run bash "${SCRIPT}" "$@" <<< y
}

secret_calls() {
    cat "${CALLS}"
}

origin_of_clone() {
    # As configured — `remote get-url` would apply the insteadOf rewrite.
    git -C "${CASE_DIR}/.cesm-mods" config --get remote.origin.url
}

# ---------------------------------------------------------------------------
# --help
# ---------------------------------------------------------------------------

@test "--help lists configured aliases with their secrets (works outside a case dir)" {
    cd "${BATS_TEST_TMPDIR}" || return 1
    CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key main=git@github.com:myorg/cesm-mods.git" \
        run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "Configured aliases"
    assert_output --regexp "extra +git@github.com:myorg/extra-mods.git +\(secret: extra-deploy-key\)"
    assert_output --regexp "main +git@github.com:myorg/cesm-mods.git +\(secret: default precedence\)"
    assert_output --partial "CESM_MODS_DEFAULT_SECRET"
}

@test "--help says when no aliases are configured" {
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "none configured"
    assert_output --partial "cesm_mods.aliases"
}

# ---------------------------------------------------------------------------
# Alias resolution
# ---------------------------------------------------------------------------

@test "-r <alias> resolves to the alias URL and the alias's secret" {
    export CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key"
    export CESM_MODS_DEFAULT_SECRET="default-deploy-key"
    apply_mods -r extra
    assert_success
    [ "$(secret_calls)" = "aws:extra-deploy-key" ]
    [ "$(origin_of_clone)" = "git@github.com:myorg/extra-mods.git" ]
    [ "$(cat .cesm-mods/marker)" = "extra-mods.git" ]
}

@test "aliases may be comma- and/or space-separated" {
    export CESM_MODS_ALIASES="a=git@github.com:myorg/cesm-mods.git#a-key, extra=git@github.com:myorg/extra-mods.git#extra-key"
    apply_mods -r extra
    assert_success
    [ "$(secret_calls)" = "aws:extra-key" ]
}

@test "a full URL that an alias names uses the alias's secret, not the default's" {
    export CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key"
    export CESM_MODS_DEFAULT_SECRET="default-deploy-key"
    apply_mods -r git@github.com:myorg/extra-mods   # no .git — still matches
    assert_success
    [ "$(secret_calls)" = "aws:extra-deploy-key" ]
}

@test "an alias without #secret for the default repo uses the cluster default secret" {
    export CESM_MODS_ALIASES="main=git@github.com:myorg/cesm-mods.git"
    export CESM_MODS_DEFAULT_SECRET="default-deploy-key"
    apply_mods -r main
    assert_success
    [ "$(secret_calls)" = "aws:default-deploy-key" ]
}

@test "CESM_MODS_REPO may itself name an alias" {
    export CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key"
    export CESM_MODS_REPO="extra"
    apply_mods
    assert_success
    [ "$(secret_calls)" = "aws:extra-deploy-key" ]
    [ "$(origin_of_clone)" = "git@github.com:myorg/extra-mods.git" ]
}

@test "malformed alias entries are warned about and ignored" {
    export CESM_MODS_ALIASES="no-equals-sign =git@github.com:myorg/x.git extra=git@github.com:myorg/extra-mods.git#k"
    apply_mods -r extra
    assert_success
    assert_output --partial "ignoring malformed CESM_MODS_ALIASES entry 'no-equals-sign'"
    [ "$(secret_calls)" = "aws:k" ]
}

# ---------------------------------------------------------------------------
# Secret precedence
# ---------------------------------------------------------------------------

@test "explicit CESM_MODS_SECRET beats the alias's secret" {
    export CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key"
    export CESM_MODS_SECRET="hand-set-key"
    apply_mods -r extra
    assert_success
    [ "$(secret_calls)" = "aws:hand-set-key" ]
}

@test "-s beats CESM_MODS_SECRET and the alias's secret" {
    export CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key"
    export CESM_MODS_SECRET="hand-set-key"
    apply_mods -r extra -s flag-key
    assert_success
    [ "$(secret_calls)" = "aws:flag-key" ]
}

@test "hand-set CESM_MODS_SECRET with a full URL keeps working (pre-alias workaround)" {
    export CESM_MODS_DEFAULT_SECRET="default-deploy-key"
    CESM_MODS_SECRET=extra-deploy-key apply_mods -r git@github.com:myorg/extra-mods.git
    assert_success
    [ "$(secret_calls)" = "aws:extra-deploy-key" ]
    [ "$(origin_of_clone)" = "git@github.com:myorg/extra-mods.git" ]
}

@test "the cluster default secret is used for the default repo" {
    export CESM_MODS_DEFAULT_SECRET="default-deploy-key"
    apply_mods
    assert_success
    [ "$(secret_calls)" = "aws:default-deploy-key" ]
    [ "$(origin_of_clone)" = "git@github.com:myorg/cesm-mods.git" ]
}

@test "the cluster default secret is used when -r names the default repo explicitly" {
    export CESM_MODS_DEFAULT_SECRET="default-deploy-key"
    apply_mods -r git@github.com:myorg/cesm-mods.git
    assert_success
    [ "$(secret_calls)" = "aws:default-deploy-key" ]
}

@test "the cluster default secret is NOT used for another repo (built-in fallback instead)" {
    export CESM_MODS_DEFAULT_SECRET="default-deploy-key"
    apply_mods -r git@github.com:myorg/extra-mods.git
    assert_success
    [ "$(secret_calls)" = "aws:cesm-github-deploy-key" ]
}

@test "with nothing configured the built-in fallback secret is used" {
    apply_mods
    assert_success
    [ "$(secret_calls)" = "aws:cesm-github-deploy-key" ]
}

@test "AWS with no region (no env, no metadata) fails clearly instead of guessing one" {
    unset AWS_REGION
    apply_mods
    assert_failure
    assert_output --partial "AWS region unknown"
    [ -z "$(secret_calls)" ]
}

@test "GCP: the resolved secret is what Secret Manager is asked for" {
    cat > "${STUB_BIN}/curl" <<'EOF'
#!/bin/bash
echo "test-project"
EOF
    export CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key"
    apply_mods -r extra
    assert_success
    assert_output --partial "GCP Secret Manager"
    [ "$(secret_calls)" = "gcp:extra-deploy-key" ]
}

# ---------------------------------------------------------------------------
# -r validation
# ---------------------------------------------------------------------------

@test "a bare unknown word fails before any secret fetch and leaves the clone intact" {
    export CESM_MODS_ALIASES="extra=git@github.com:myorg/extra-mods.git#extra-deploy-key"
    git clone -q git@github.com:myorg/cesm-mods.git .cesm-mods
    apply_mods -r carma
    assert_failure
    assert_output --partial "'-r carma' is neither a git URL nor a configured alias"
    assert_output --regexp "extra +git@github.com:myorg/extra-mods.git"
    [ ! -s "${CALLS}" ]
    [ "$(origin_of_clone)" = "git@github.com:myorg/cesm-mods.git" ]
    [ "$(cat .cesm-mods/marker)" = "cesm-mods.git" ]
}

@test "a bare unknown word with no aliases configured says how to add them" {
    apply_mods -r carma
    assert_failure
    assert_output --partial "none configured"
    [ ! -s "${CALLS}" ]
}

@test "an invalid CESM_MODS_REPO fails before any secret fetch" {
    export CESM_MODS_REPO="carma"
    apply_mods
    assert_failure
    assert_output --partial "CESM_MODS_REPO='carma' is neither a git URL nor a configured alias"
    [ ! -s "${CALLS}" ]
}

@test "-r with no argument fails cleanly" {
    apply_mods -r
    assert_failure
    assert_output --partial "needs a git URL or an alias"
}

@test "a URL that fails to clone does not destroy the existing clone" {
    git clone -q git@github.com:myorg/cesm-mods.git .cesm-mods
    apply_mods -r git@github.com:myorg/does-not-exist.git
    assert_failure
    [ "$(origin_of_clone)" = "git@github.com:myorg/cesm-mods.git" ]
    [ "$(cat .cesm-mods/marker)" = "cesm-mods.git" ]
    run bash -c 'ls -d .cesm-mods.new-* 2>/dev/null'
    assert_output ""
}

@test "switching repos re-clones and replaces the old clone" {
    git clone -q git@github.com:myorg/cesm-mods.git .cesm-mods
    apply_mods -r git@github.com:myorg/extra-mods.git
    assert_success
    assert_output --partial "Re-cloning"
    [ "$(origin_of_clone)" = "git@github.com:myorg/extra-mods.git" ]
    [ "$(cat .cesm-mods/marker)" = "extra-mods.git" ]
}

# ---------------------------------------------------------------------------
# Default ref (CESM_MODS_REF, from clusters.yaml cesm_mods.ref)
# ---------------------------------------------------------------------------

# Adds branch $2 to repo $1, with its own marker content.
add_branch() {
    local dir="${REPOS}/$1"
    git -C "${dir}" checkout -q -b "$2"
    echo "$1@$2" > "${dir}/marker"
    git -C "${dir}" -c user.name=t -c user.email=t@example.com commit -q -am "on $2"
    git -C "${dir}" checkout -q main
}

clone_branch() {
    git -C "${CASE_DIR}/.cesm-mods" rev-parse --abbrev-ref HEAD
}

@test "CESM_MODS_REF sets the default ref when -b is not given" {
    add_branch cesm-mods.git feature
    export CESM_MODS_REF="feature"
    apply_mods
    assert_success
    assert_output --partial "ref: feature"
    [ "$(clone_branch)" = "feature" ]
    [ "$(cat .cesm-mods/marker)" = "cesm-mods.git@feature" ]
}

@test "-b wins over CESM_MODS_REF" {
    add_branch cesm-mods.git feature
    export CESM_MODS_REF="feature"
    apply_mods -b main
    assert_success
    [ "$(clone_branch)" = "main" ]
    [ "$(cat .cesm-mods/marker)" = "cesm-mods.git" ]
}

@test "unset or empty CESM_MODS_REF defaults to main" {
    add_branch cesm-mods.git feature
    export CESM_MODS_REF=""
    apply_mods
    assert_success
    [ "$(clone_branch)" = "main" ]
}

@test "CESM_MODS_REF switches an existing clone on re-run" {
    add_branch cesm-mods.git feature
    git clone -q git@github.com:myorg/cesm-mods.git .cesm-mods
    export CESM_MODS_REF="feature"
    apply_mods
    assert_success
    assert_output --partial "Switching to 'feature'"
    [ "$(clone_branch)" = "feature" ]
}

@test "--help documents CESM_MODS_REF" {
    run bash "${SCRIPT}" --help
    assert_success
    assert_output --partial "CESM_MODS_REF"
}

@test "re-running on the same repo pulls in place instead of re-cloning" {
    git clone -q git@github.com:myorg/cesm-mods.git .cesm-mods
    apply_mods
    assert_success
    assert_output --partial "Pulling latest changes on branch 'main'"
    refute_output --partial "Re-cloning"
}

@test "https:// URLs pass validation" {
    apply_mods -r https://github.com/myorg/extra-mods.git
    assert_success
    [ "$(origin_of_clone)" = "https://github.com/myorg/extra-mods.git" ]
}

@test "absolute local paths pass validation" {
    apply_mods -r "${REPOS}/extra-mods.git"
    assert_success
    [ "$(cat .cesm-mods/marker)" = "extra-mods.git" ]
}
