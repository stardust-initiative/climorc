#!/usr/bin/env bats
# Regression coverage for gcp/terraform/cesm-hpc/deploy.sh repo-root resolution.
#
# Bug: each deployment invokes deploy.sh through a symlink
# (deployments/<x>/deploy.sh -> ../../deploy.sh), so bash sets BASH_SOURCE to the
# symlink path and SCRIPT_DIR becomes the *deployment* dir. A fixed
# "${SCRIPT_DIR}/../../.." offset then landed in gcp/terraform (no pyproject.toml),
# the pyproject grep exited 2, and under `set -euo pipefail` that failing command
# substitution aborted the whole script BEFORE its first echo — exit 2, no output,
# the ":-" version-floor fallback never reached. This is the only way climorc ever
# invokes deploy.sh, so create/destroy were both dead.
#
# These tests run the REAL script hermetically: a throwaway repo-shaped tree with
# the deployment symlink, and gcluster/gcloud/terraform stubbed on PATH so nothing
# touches the cloud.

load helpers

setup() {
    local real_script="${REPO_ROOT}/gcp/terraform/cesm-hpc/deploy.sh"

    FAKE="${BATS_TEST_TMPDIR}/repo"
    DEP="${FAKE}/gcp/terraform/cesm-hpc/deployments/us-central1-b-dev"
    mkdir -p "${DEP}/blueprints" "${DEP}/gcluster-out"

    # Repo-root pyproject with the tool floor the script sources.
    cat > "${FAKE}/pyproject.toml" <<'EOF'
[tool.climorc.min_tool_versions]
gcluster = "1.94.0"
EOF

    # The real script at its real relative home, reached via the deployment symlink
    # exactly as climorc does (cwd = deployment dir, argv0 = ./deploy.sh).
    cp "${real_script}" "${FAKE}/gcp/terraform/cesm-hpc/deploy.sh"
    ln -s ../../deploy.sh "${DEP}/deploy.sh"

    printf 'blueprint_name: test\n' > "${DEP}/blueprints/cesm-slurm.yaml"
    cat > "${DEP}/terraform.tfvars" <<'EOF'
project_id      = "test-project"
region          = "us-central1"
zone            = "us-central1-b"
deployment_name = "cesm-usc1b-dev"
gcs_data_bucket = "test-model-data-usc1-dev"
EOF

    # Optional per-root backend override. climorc normally exports TFSTATE_BUCKET
    # instead; this file is the fallback for a hand-run ./deploy.sh.
    printf 'bucket = "test-tfstate"\n' > "${DEP}/backend.hcl"

    # Stub external tools so check_prerequisites passes and `create` is a no-op.
    STUB="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${STUB}"
    _make_gcluster_stub "1.94.0"
    printf '#!/usr/bin/env bash\nexit 0\n' > "${STUB}/gcloud"
    printf '#!/usr/bin/env bash\nexit 0\n' > "${STUB}/terraform"
    chmod +x "${STUB}/gcloud" "${STUB}/terraform"
    PATH="${STUB}:${PATH}"
}

# Write a gcluster stub that reports version $1; every subcommand is a no-op.
# $1 is expanded now (the reported version); \$1 stays literal (the stub's own arg).
_make_gcluster_stub() {
    cat > "${STUB}/gcluster" <<EOF
#!/usr/bin/env bash
if [ "\$1" = "--version" ]; then echo "gcluster version v${1}"; exit 0; fi
exit 0
EOF
    chmod +x "${STUB}/gcluster"
}

@test "deploy.sh create via the per-deployment symlink runs (no exit-2 abort)" {
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_success
    assert_output --partial "Creating Deployment from Blueprint"
    assert_output --partial "PROJECT_ID:      test-project"
}

@test "deploy.sh sources the gcluster floor from repo-root pyproject.toml when symlinked" {
    # A distinctive floor above the stub's version: the version gate must fire.
    # It can only fire if the floor was read from the walked-up repo root — the
    # broken fixed-offset path finds no pyproject and silently uses the fallback,
    # which would let this pass. So "too old" proves the walk works.
    cat > "${FAKE}/pyproject.toml" <<'EOF'
[tool.climorc.min_tool_versions]
gcluster = "9.99.0"
EOF
    _make_gcluster_stub "1.94.0"
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_failure
    assert_output --partial "too old"
    assert_output --partial "9.99.0"
}

# -----------------------------------------------------------------------------
# Partial-backend wiring: the org-specific state bucket is NOT in the tracked
# blueprint or backend.tf. deploy.sh must read it from the gitignored backend.hcl
# and hand it (plus the data bucket) to gcluster as blueprint vars, or the
# generated cluster-layer state silently falls back to local/gcluster-out state.
# -----------------------------------------------------------------------------

@test "deploy.sh passes tfstate_bucket and cesm_data_bucket to gcluster" {
    # Record gcluster's argv so we can assert on the --vars it received.
    CALLS="${BATS_TEST_TMPDIR}/gcluster-calls"
    cat > "${STUB}/gcluster" <<EOF
#!/usr/bin/env bash
if [ "\$1" = "--version" ]; then echo "gcluster version v1.94.0"; exit 0; fi
echo "\$@" >> "${CALLS}"
exit 0
EOF
    chmod +x "${STUB}/gcluster"

    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_success

    run cat "${CALLS}"
    assert_output --partial "--vars tfstate_bucket=test-tfstate"
    assert_output --partial "--vars cesm_data_bucket=test-model-data-usc1-dev"
}

@test "deploy.sh falls back to backend.hcl when TFSTATE_BUCKET is unset" {
    # climorc exports TFSTATE_BUCKET; a hand-run ./deploy.sh has neither, so the
    # per-root override file is the remaining source.
    cd "${DEP}"
    FORCE=true run env -u TFSTATE_BUCKET ./deploy.sh create
    assert_success
    assert_output --partial "TFSTATE_BUCKET:  test-tfstate"
}

@test "deploy.sh fails with the fix when neither TFSTATE_BUCKET nor backend.hcl exists" {
    rm -f "${DEP}/backend.hcl"
    cd "${DEP}"
    FORCE=true run env -u TFSTATE_BUCKET ./deploy.sh create
    assert_failure
    assert_output --partial "TFSTATE_BUCKET is required"
    assert_output --partial "climorc gcp cluster create/deploy exports it for you"
}

@test "deploy.sh honors an explicit TFSTATE_BUCKET over backend.hcl" {
    cd "${DEP}"
    FORCE=true TFSTATE_BUCKET=override-tfstate run ./deploy.sh create
    assert_success
    assert_output --partial "TFSTATE_BUCKET:  override-tfstate"
}

# -----------------------------------------------------------------------------
# slurm-gcp script patches (issue #208).
#
# `gcluster create` unpacks Google's slurm-gcp Python into the generated tree, and
# Terraform zips exactly that tree into the bucket the VMs unzip on boot. deploy.sh
# re-applies our patches there after every create (gcluster regenerates the tree),
# opt-in per cluster: `patches:` in clusters.yaml, which climorc/workspace.py turns
# into these symlinks in the rendered root. These tests cover deploy.sh's half of that
# contract -- given a patches/ dir, it applies them -- independently of who wrote it.
#
# The fixtures below reproduce the upstream text VERBATIM, so if a Cluster Toolkit
# upgrade rewrites those functions these tests fail here rather than on a cluster.
# -----------------------------------------------------------------------------

# Materialize the slurm_files scripts the way `gcluster create` would.
_make_slurm_gcp_scripts() {
    SCRIPTS="${DEP}/gcluster-out/cesm-usc1b-dev/_modules/embedded/community/modules/scheduler/schedmd-slurm-gcp-v6-controller/modules/slurm_files/scripts"
    mkdir -p "${SCRIPTS}"

    cat > "${SCRIPTS}/util.py" <<'EOF'
def update_config(cfg: NSDict) -> None:
    global _lkp
    _lkp = Lookup(cfg)

def scontrol_reconfigure(lkp: Lookup) -> None:
    log.info("Running systemctl restart slurmctld.service")
    run("sudo systemctl restart slurmctld.service", timeout=30)
    log.info("Running scontrol reconfigure")
    run(f"{lkp.scontrol} reconfigure")

def slurm_version_gte(v1: str, v2: str) -> bool:
    return False
EOF

    cat > "${SCRIPTS}/slurmsync.py" <<'EOF'
def update_topology(lkp: util.Lookup) -> None:
    updated, summary = _generate_topology(lkp) # type: ignore[attr-defined]

    if updated:
        log.info("Topology configuration updated. Reconfiguring Slurm.")
        util.scontrol_reconfigure(lkp)
        # Safe summary only after Slurm got reconfigured, so summary reflects Slurm POV
        summary.dump(lkp)


def delete_reservation(lkp: util.Lookup, reservation_name: str) -> None:
    util.run(f"{lkp.scontrol} delete reservation {reservation_name}")
EOF
}

# Opt the fake deployment in, exactly as a real one does: symlink the shared patch.
_optin_topology_patch() {
    mkdir -p "${FAKE}/gcp/terraform/cesm-hpc/patches" "${DEP}/patches"
    cp "${REPO_ROOT}/gcp/terraform/cesm-hpc/patches/slurm-gcp-topology-no-restart.patch" \
        "${FAKE}/gcp/terraform/cesm-hpc/patches/"
    ln -s ../../../patches/slurm-gcp-topology-no-restart.patch \
        "${DEP}/patches/slurm-gcp-topology-no-restart.patch"
}

@test "deploy.sh applies no patches when the deployment has no patches/ dir" {
    # Patches are opt-in: shipping one in the shared dir must not reach a
    # deployment that has not symlinked it (dev rides a fix before prod).
    _make_slurm_gcp_scripts
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_success
    refute_output --partial "Applied slurm-gcp patch"
    run grep -q "def scontrol_reconfigure(lkp: Lookup) -> None:" "${SCRIPTS}/util.py"
    assert_success
    run grep -q "restart=False" "${SCRIPTS}/slurmsync.py"
    assert_failure
}

@test "deploy.sh applies the topology patch into the gcluster-generated scripts" {
    _make_slurm_gcp_scripts
    _optin_topology_patch
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_success
    assert_output --partial "Applied slurm-gcp patch: slurm-gcp-topology-no-restart.patch"

    # The restart becomes conditional...
    run grep -q "def scontrol_reconfigure(lkp: Lookup, restart: bool = True) -> None:" "${SCRIPTS}/util.py"
    assert_success
    # ...and the topology path opts out of it. This is the whole fix: without it a
    # node registering within 300s of the restart is falsely flagged not responding.
    run grep -q "util.scontrol_reconfigure(lkp, restart=False)" "${SCRIPTS}/slurmsync.py"
    assert_success
}

@test "deploy.sh leaves the config-change path restarting slurmctld" {
    # Deliberately scoped: only the topology path drops the restart. The
    # config/node-set path still needs it, and adding nodes documentedly does.
    _make_slurm_gcp_scripts
    _optin_topology_patch
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_success
    run grep -q 'run("sudo systemctl restart slurmctld.service", timeout=30)' "${SCRIPTS}/util.py"
    assert_success
}

@test "deploy.sh re-create is idempotent with an already-applied patch" {
    # gcluster normally regenerates the tree, but a partially-regenerated or
    # re-run create must not trip patch's reversal prompt.
    _make_slurm_gcp_scripts
    _optin_topology_patch
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_success
    FORCE=true run ./deploy.sh create
    assert_success
    assert_output --partial "already applied"
    run grep -c "restart=False" "${SCRIPTS}/slurmsync.py"
    assert_output "1"
}

@test "deploy.sh fails loudly when a patch no longer applies" {
    # The tripwire for a Cluster Toolkit upgrade that rewrote the patched function.
    # Deploying an unpatched cluster silently would reintroduce the #208 flap.
    _make_slurm_gcp_scripts
    _optin_topology_patch
    printf 'def scontrol_reconfigure(lkp):\n    pass\n' > "${SCRIPTS}/util.py"
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_failure
    assert_output --partial "Patch does not apply"
    assert_output --partial "slurm-gcp-topology-no-restart.patch"
}

@test "deploy.sh fails when patched scripts are expected but the module moved" {
    _optin_topology_patch      # patches present, but no scripts tree generated
    cd "${DEP}"
    FORCE=true run ./deploy.sh create
    assert_failure
    assert_output --partial "slurm-gcp scripts not found"
}

# -----------------------------------------------------------------------------
# destroy / sweep (#267): a failed gcluster destroy must fail the command and must
# not be followed by the bucket sweep (surviving VMs still boot from those
# buckets); sweep failures are reported, not swallowed.
# -----------------------------------------------------------------------------

# _destroy_stubs GCLUSTER_DESTROY_RC BUCKETS RM_FAIL_URL INSTANCES: gcluster whose
# `destroy` exits as told, and a gcloud that lists BUCKETS (space-separated
# gs:// urls) / INSTANCES, fails `storage rm` for RM_FAIL_URL, and logs its argv.
_destroy_stubs() {
    GCALLS="${BATS_TEST_TMPDIR}/gcloud-calls"
    : > "${GCALLS}"
    cat > "${STUB}/gcluster" <<EOF
#!/usr/bin/env bash
if [ "\$1" = "--version" ]; then echo "gcluster version v1.94.0"; exit 0; fi
if [ "\$1" = "destroy" ]; then echo "gcluster destroy stub"; exit ${1}; fi
exit 0
EOF
    cat > "${STUB}/gcloud" <<EOF
#!/usr/bin/env bash
echo "\$*" >> "${GCALLS}"
case "\$*" in
    "storage buckets list"*) for b in ${2}; do echo "\$b"; done ;;
    "compute instances list"*) for i in ${4:-}; do echo "\$i"; done ;;
    "storage rm"*) [ "\$4" = "${3:-none}" ] && { echo "AccessDenied" >&2; exit 1; } ;;
esac
exit 0
EOF
    chmod +x "${STUB}/gcluster" "${STUB}/gcloud"
    mkdir -p "${DEP}/gcluster-out/cesm-usc1b-dev"
}

@test "deploy.sh destroy fails when gcluster destroy fails, and skips the sweep" {
    _destroy_stubs 17 "gs://cesm-usc1b-dev-startup-scripts-1/"
    cd "${DEP}"
    FORCE=true run ./deploy.sh destroy
    [ "$status" -eq 17 ]
    assert_output --partial "gcluster destroy failed (exit 17)"
    refute_output --partial "Cluster destroyed"
    refute_output --partial "Sweeping"
    run grep -c "storage" "${GCALLS}"
    assert_output "0"
}

@test "deploy.sh destroy succeeds and sweeps leftover ephemeral buckets" {
    _destroy_stubs 0 "gs://cesm-usc1b-dev-startup-scripts-1/ gs://slurm-cesmusc1bdev1/"
    cd "${DEP}"
    FORCE=true run ./deploy.sh destroy
    assert_success
    assert_output --partial "Cluster destroyed"
    assert_output --partial "Ephemeral bucket sweep complete"
    run grep -c "^storage rm --recursive" "${GCALLS}"
    assert_output "2"
    run grep -c "labels.ghpc_deployment=cesm-usc1b-dev" "${GCALLS}"
    assert_output "1"
}

@test "deploy.sh destroy reports a bucket the sweep could not remove" {
    _destroy_stubs 0 "gs://cesm-usc1b-dev-startup-scripts-1/ gs://slurm-cesmusc1bdev1/" \
        "gs://slurm-cesmusc1bdev1/"
    cd "${DEP}"
    FORCE=true run ./deploy.sh destroy
    assert_failure
    assert_output --partial "Cluster destroyed"
    assert_output --partial "Could not remove: gs://slurm-cesmusc1bdev1/"
    refute_output --partial "Ephemeral bucket sweep complete"
}

@test "deploy.sh destroy fails when the sweep cannot list buckets" {
    _destroy_stubs 0 ""
    cat > "${STUB}/gcloud" <<'EOF'
#!/usr/bin/env bash
case "$*" in "storage buckets list"*) echo "permission denied" >&2; exit 1 ;; esac
exit 0
EOF
    cd "${DEP}"
    FORCE=true run ./deploy.sh destroy
    assert_failure
    assert_output --partial "Could not list buckets to sweep"
}

@test "deploy.sh sweep refuses while VMs of the deployment still exist" {
    _destroy_stubs 0 "gs://slurm-cesmusc1bdev1/" "" "cesmusc1bdev-controller"
    cd "${DEP}"
    FORCE=true run ./deploy.sh sweep
    assert_failure
    assert_output --partial "Refusing to sweep"
    assert_output --partial "cesmusc1bdev-controller"
    run grep -c "^storage rm" "${GCALLS}"
    assert_output "0"
}

@test "deploy.sh sweep removes orphaned buckets once no VMs remain" {
    _destroy_stubs 0 "gs://slurm-cesmusc1bdev1/"
    cd "${DEP}"
    FORCE=true run ./deploy.sh sweep
    assert_success
    assert_output --partial "Ephemeral bucket sweep complete"
    run grep -c "^storage rm --recursive gs://slurm-cesmusc1bdev1/" "${GCALLS}"
    assert_output "1"
}
