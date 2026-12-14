#!/bin/bash
# =============================================================================
# CESM Cluster Deployment Script for GCP Cluster Toolkit
# =============================================================================
# Wrapper script for deploying CESM HPC clusters using gcluster.
#
# Prerequisites:
#   - Google Cloud SDK (gcloud) installed and authenticated
#   - Cluster Toolkit (gcluster) >= v1.94.0 installed. This is the minimum
#     release that targets slurm-gcp 6.12 (the line that ships the Rocky 9
#     base image these blueprints build on) AND relaxes the Terraform core
#     pin to ">= 1.12.2"; the 6.12 releases v1.86-v1.92 exact-pin Terraform
#     "= 1.12.2" and will not run with our Terraform. (issue #91)
#   - Terraform installed
#
# Usage:
#   ./deploy.sh create   - Generate Terraform from blueprint
#   ./deploy.sh deploy   - Deploy the cluster
#   ./deploy.sh destroy  - Destroy the cluster (fails if gcluster destroy fails)
#   ./deploy.sh sweep    - Remove orphaned ephemeral buckets (no VMs may remain)
#   ./deploy.sh status   - Show cluster status
#   ./deploy.sh ssh      - SSH to controller
#
# Configuration:
#   Set environment variables or create terraform.tfvars:
#     PROJECT_ID       - GCP project ID (required; tfvars project_id)
#     REGION           - GCP region (required; or `region` in terraform.tfvars)
#     ZONE             - GCP zone (required; or `zone` in terraform.tfvars)
#     DEPLOYMENT_NAME  - Cluster name (default: cesm-cluster)
#     CESM_DATA_BUCKET - CESM input/output bucket (required; tfvars gcs_data_bucket)
#     TFSTATE_BUCKET   - gcluster state bucket (required; exported by climorc from
#                        CLIMORC_TF_STATE_BUCKET / {prefix}-tfstate, so both state
#                        layers share one bucket. Falls back to a per-root
#                        backend.hcl when run by hand.)
# =============================================================================

set -euo pipefail

# Script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BLUEPRINT_DIR="${SCRIPT_DIR}/blueprints"
GCLUSTER_OUT_DIR="${SCRIPT_DIR}/gcluster-out"
BLUEPRINT_FILE="${BLUEPRINT_DIR}/cesm-slurm.yaml"

# Minimum Cluster Toolkit (gcluster) version. The blueprints build on the
# Rocky 9 base image, which SchedMD ships only under slurm-gcp 6.12; the
# first Toolkit release that targets 6.12 and accepts our Terraform (core
# pin ">= 1.12.2" rather than the "= 1.12.2" of v1.86-v1.92) is v1.94.0.
#
# Single source of truth: [tool.climorc.min_tool_versions] in the repo-root
# pyproject.toml (also read by `climorc doctor`). Parsed here with grep/sed to
# avoid a second literal that could drift; the ":-" fallback keeps this script
# working if run from a copy without the repo tree.
#
# Find the repo root by walking up to the nearest ancestor with a pyproject.toml.
# A fixed offset from SCRIPT_DIR does NOT work: when invoked via the per-deployment
# `deploy.sh` symlink, bash sets BASH_SOURCE to the symlink path (not its target),
# so SCRIPT_DIR is the deployment dir — two levels deeper than this script's real
# home — and "../../.." lands in gcp/terraform, which has no pyproject.toml. The
# grep + ":-" fallback (with `|| true`, so a missing file can't trip `set -e` in
# this command substitution) then quietly falls back to the pinned floor.
_repo_root="${SCRIPT_DIR}"
while [ "${_repo_root}" != "/" ] && [ ! -f "${_repo_root}/pyproject.toml" ]; do
    _repo_root="$(dirname "${_repo_root}")"
done
MIN_GCLUSTER_VERSION="$(grep -E '^gcluster = ' "${_repo_root}/pyproject.toml" 2>/dev/null | sed -E 's/.*"([0-9.]+)".*/\1/' || true)"
MIN_GCLUSTER_VERSION="${MIN_GCLUSTER_VERSION:-1.94.0}"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# -----------------------------------------------------------------------------
# Helper Functions
# -----------------------------------------------------------------------------

log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

log_header() {
    echo -e "${BLUE}================================================${NC}"
    echo -e "${BLUE}$1${NC}"
    echo -e "${BLUE}================================================${NC}"
}

check_prerequisites() {
    local missing=()

    if ! command -v gcloud &> /dev/null; then
        missing+=("gcloud (Google Cloud SDK)")
    fi

    if ! command -v gcluster &> /dev/null; then
        missing+=("gcluster (Cluster Toolkit)")
    fi

    if ! command -v terraform &> /dev/null; then
        missing+=("terraform")
    fi

    # Only needed by deployments that carry patches/ (see apply_slurm_gcp_patches).
    if [ -d "${SCRIPT_DIR}/patches" ] && ! command -v patch &> /dev/null; then
        missing+=("patch (GNU patch)")
    fi

    if [ ${#missing[@]} -gt 0 ]; then
        log_error "Missing required tools:"
        for tool in "${missing[@]}"; do
            echo "  - $tool"
        done
        echo ""
        echo "Install Cluster Toolkit: https://cloud.google.com/hpc-toolkit/docs/setup/install-toolkit"
        exit 1
    fi

    check_gcluster_version
}

# Enforce the minimum gcluster version (slurm-gcp 6.12 / Rocky 9 base image).
# Older Toolkits either target slurm-gcp 6.11 (no Rocky 9 image, control-plane
# mismatch) or exact-pin an incompatible Terraform. (issue #91)
check_gcluster_version() {
    local raw ver
    raw="$(gcluster --version 2>/dev/null | grep -oE 'v?[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
    ver="${raw#v}"
    if [ -z "$ver" ]; then
        log_warn "Could not determine gcluster version; require >= ${MIN_GCLUSTER_VERSION} (slurm-gcp 6.12 / Rocky 9)."
        return
    fi
    # ver is acceptable iff MIN sorts first (i.e. MIN <= ver) under version sort.
    if [ "$(printf '%s\n%s\n' "$MIN_GCLUSTER_VERSION" "$ver" | sort -V | head -1)" != "$MIN_GCLUSTER_VERSION" ]; then
        log_error "gcluster ${ver} is too old. These blueprints require >= ${MIN_GCLUSTER_VERSION}"
        log_error "(the slurm-gcp 6.12 / Rocky 9 toolchain — see prerequisites). Upgrade/rebuild Cluster Toolkit."
        exit 1
    fi
}

# -----------------------------------------------------------------------------
# Configuration Loading
# -----------------------------------------------------------------------------

load_config() {
    # Load from terraform.tfvars if exists
    if [ -f "${SCRIPT_DIR}/terraform.tfvars" ]; then
        log_info "Loading configuration from terraform.tfvars"
        # Extract values from tfvars (simple key = "value" format)
        while IFS='=' read -r key value; do
            key=$(echo "$key" | tr -d ' ')
            value=$(echo "$value" | tr -d ' "')
            case "$key" in
                project_id) PROJECT_ID="${PROJECT_ID:-$value}" ;;
                region) REGION="${REGION:-$value}" ;;
                zone) ZONE="${ZONE:-$value}" ;;
                deployment_name) DEPLOYMENT_NAME="${DEPLOYMENT_NAME:-$value}" ;;
                gcs_data_bucket) CESM_DATA_BUCKET="${CESM_DATA_BUCKET:-$value}" ;;
            esac
        done < <(grep -v '^#' "${SCRIPT_DIR}/terraform.tfvars" | grep '=')
    fi

    # The gcluster (cluster-layer) state bucket. climorc exports TFSTATE_BUCKET
    # (the same value it passes to `terraform init -backend-config=bucket=`), so
    # both state layers always land in one bucket. Falling back to a per-root
    # backend.hcl keeps a hand-run ./deploy.sh working, and lets a root that pins
    # an override use that override here too.
    if [ -z "${TFSTATE_BUCKET:-}" ] && [ -f "${SCRIPT_DIR}/backend.hcl" ]; then
        log_info "Loading state bucket from backend.hcl"
        TFSTATE_BUCKET="$(grep -E '^\s*bucket\s*=' "${SCRIPT_DIR}/backend.hcl" \
            | head -1 | cut -d= -f2- | tr -d ' "')"
    fi

    # Set defaults
    PROJECT_ID="${PROJECT_ID:-}"
    TFSTATE_BUCKET="${TFSTATE_BUCKET:-}"
    CESM_DATA_BUCKET="${CESM_DATA_BUCKET:-}"
    REGION="${REGION:-}"
    ZONE="${ZONE:-}"
    DEPLOYMENT_NAME="${DEPLOYMENT_NAME:-cesm-cluster}"
    DEPLOYMENT_DIR="${GCLUSTER_OUT_DIR}/${DEPLOYMENT_NAME}"

    # Validate required settings (climorc renders all three into terraform.tfvars)
    if [ -z "${PROJECT_ID}" ]; then
        log_error "PROJECT_ID is required"
        echo ""
        echo "Set it via:"
        echo "  export PROJECT_ID=your-project-id"
        echo "  or add 'project_id = \"your-project-id\"' to terraform.tfvars"
        exit 1
    fi
    if [ -z "${REGION}" ] || [ -z "${ZONE}" ]; then
        log_error "REGION and ZONE are required (there is no default region)"
        echo ""
        echo "Set them via:"
        echo "  export REGION=<region> ZONE=<zone>"
        echo "  or add 'region'/'zone' to terraform.tfvars"
        exit 1
    fi
    if [ -z "${TFSTATE_BUCKET}" ]; then
        log_error "TFSTATE_BUCKET is required (the gcluster state bucket)"
        echo ""
        echo "Set it via:"
        echo "  export TFSTATE_BUCKET=your-tfstate-bucket"
        echo "  (climorc gcp cluster create/deploy exports it for you)"
        exit 1
    fi
    if [ -z "${CESM_DATA_BUCKET}" ]; then
        log_error "CESM_DATA_BUCKET is required (the CESM input/output bucket)"
        echo ""
        echo "Set it via:"
        echo "  add 'gcs_data_bucket = \"your-bucket\"' to ${SCRIPT_DIR}/terraform.tfvars"
        echo "  or export CESM_DATA_BUCKET=your-bucket"
        exit 1
    fi
}

show_config() {
    echo ""
    echo "Configuration:"
    echo "  PROJECT_ID:      ${PROJECT_ID}"
    echo "  REGION:          ${REGION}"
    echo "  ZONE:            ${ZONE}"
    echo "  DEPLOYMENT_NAME: ${DEPLOYMENT_NAME}"
    echo "  DEPLOYMENT_DIR:  ${DEPLOYMENT_DIR}"
    echo "  TFSTATE_BUCKET:  ${TFSTATE_BUCKET}"
    echo "  CESM_DATA_BUCKET:${CESM_DATA_BUCKET}"
    echo ""
}

# -----------------------------------------------------------------------------
# slurm-gcp script patches
# -----------------------------------------------------------------------------
# `gcluster create` unpacks Google's slurm-gcp Python (slurmsync.py, util.py, ...)
# out of the gcluster binary into ${DEPLOYMENT_DIR}/_modules/embedded/. Terraform
# then zips exactly that directory into slurm-gcp-devel{,-controller}.zip in the
# cluster's GCS bucket, and every VM's startup script unzips it over /slurm/scripts
# on boot. So patching the generated tree here is how a slurm-gcp fix reaches the
# cluster: no image rebuild, no Ansible, no fork of Google's repo.
#
# `gcluster create` regenerates _modules/embedded from the binary every run, which
# is why this has to re-apply on each create rather than being committed.
#
# Patches are OPT-IN PER DEPLOYMENT: a deployment gets them by symlinking the
# shared patch into its own patches/ dir (same idiom as the shared Terraform
# templates), so a fix can ride dev before prod. See ../../patches/.
apply_slurm_gcp_patches() {
    local patch_dir="${SCRIPT_DIR}/patches"
    [ -d "${patch_dir}" ] || return 0

    local patches=()
    local p
    for p in "${patch_dir}"/*.patch; do
        [ -e "${p}" ] && patches+=("${p}")
    done
    [ ${#patches[@]} -gt 0 ] || return 0

    local scripts_dir="${DEPLOYMENT_DIR}/_modules/embedded/community/modules/scheduler/schedmd-slurm-gcp-v6-controller/modules/slurm_files/scripts"
    if [ ! -d "${scripts_dir}" ]; then
        log_error "slurm-gcp scripts not found: ${scripts_dir}"
        echo "Cannot apply ${#patches[@]} patch(es) from ${patch_dir}."
        echo "The Cluster Toolkit may have moved the slurm_files module."
        exit 1
    fi

    for p in "${patches[@]}"; do
        # A cleanly reversible patch is one already applied — `gcluster create`
        # normally regenerates the tree from scratch, but a re-run over a kept
        # tree must be a no-op, not a failure. (--forward alone does not do this:
        # it skips the hunks but still exits non-zero.)
        if patch -p1 -d "${scripts_dir}" --reverse --dry-run < "${p}" > /dev/null 2>&1; then
            log_info "slurm-gcp patch already applied: $(basename "${p}")"
            continue
        fi
        # Anything else that will not apply is a hard failure: it means a gcluster
        # upgrade changed the upstream file, and silently deploying an unpatched
        # cluster would reintroduce the bug the patch exists to fix.
        if ! patch -p1 -d "${scripts_dir}" --forward --dry-run < "${p}" > /dev/null 2>&1; then
            log_error "Patch does not apply: ${p}"
            echo ""
            echo "The Cluster Toolkit ($(gcluster --version | head -1)) has changed the"
            echo "slurm-gcp scripts this patch targets. Refresh or retire the patch:"
            echo "  1. Check whether upstream fixed it (then just delete the patch + symlink)."
            echo "  2. Otherwise rebase it against ${scripts_dir}"
            exit 1
        fi
        patch -p1 -d "${scripts_dir}" --forward --silent < "${p}"
        log_info "Applied slurm-gcp patch: $(basename "${p}")"
    done
}

# -----------------------------------------------------------------------------
# Commands
# -----------------------------------------------------------------------------

cmd_create() {
    log_header "Creating Deployment from Blueprint"
    load_config
    show_config

    # Check if blueprint exists
    if [ ! -f "${BLUEPRINT_FILE}" ]; then
        log_error "Blueprint not found: ${BLUEPRINT_FILE}"
        exit 1
    fi

    # Create gcluster output directory
    mkdir -p "${GCLUSTER_OUT_DIR}"

    # Build gcluster create flags
    # tfstate_bucket is referenced only from terraform_backend_defaults, which the
    # unused-variable validator does not scan — it is genuinely used, so skip just
    # that check. (`--backend-config` is NOT the alternative: it replaces the whole
    # backend block and drops the blueprint's state prefix.)
    local gcluster_flags=(--skip-validators test_deployment_variable_not_used)
    if [ -d "${DEPLOYMENT_DIR}" ]; then
        # --force also overrides gcluster's guard against regenerating a
        # deployment folder created by a different Cluster Toolkit version.
        # Without it, recreating over a stale gcluster-out/ from an older
        # toolkit fails ("ghpc_version has changed ... Use --force"). Overwrite
        # is an explicit choice (FORCE=true or interactive y), so honor it fully.
        if [ "${FORCE:-}" = "true" ]; then
            log_warn "Overwriting existing deployment: ${DEPLOYMENT_DIR}"
            gcluster_flags+=(--overwrite-deployment --force)
        else
            log_warn "Deployment directory already exists: ${DEPLOYMENT_DIR}"
            read -p "Do you want to overwrite it? (y/N) " -n 1 -r
            echo
            if [[ ! $REPLY =~ ^[Yy]$ ]]; then
                log_info "Aborted"
                exit 0
            fi
            gcluster_flags+=(--overwrite-deployment --force)
        fi
    fi

    log_info "Generating Terraform configuration..."
    gcluster create "${BLUEPRINT_FILE}" \
        -o "${GCLUSTER_OUT_DIR}" \
        "${gcluster_flags[@]}" \
        --vars "project_id=${PROJECT_ID}" \
        --vars "region=${REGION}" \
        --vars "zone=${ZONE}" \
        --vars "deployment_name=${DEPLOYMENT_NAME}" \
        --vars "tfstate_bucket=${TFSTATE_BUCKET}" \
        --vars "cesm_data_bucket=${CESM_DATA_BUCKET}"

    apply_slurm_gcp_patches

    log_info "Deployment created at: ${DEPLOYMENT_DIR}"
    echo ""
    echo "Next steps:"
    echo "  1. Review the generated Terraform: ${DEPLOYMENT_DIR}"
    echo "  2. Run: ./deploy.sh deploy"
}

cmd_deploy() {
    log_header "Deploying CESM Cluster"
    load_config
    show_config

    # Check if deployment exists
    if [ ! -d "${DEPLOYMENT_DIR}" ]; then
        log_error "Deployment not found: ${DEPLOYMENT_DIR}"
        echo "Run './deploy.sh create' first"
        exit 1
    fi

    log_info "Deploying cluster (this may take 10-15 minutes)..."
    gcluster deploy "${DEPLOYMENT_DIR}" --auto-approve

    log_info "Cluster deployed successfully!"
    echo "  CESM initialization runs automatically on the controller."
    echo ""
    echo "Next steps:"
    echo "  1. Check status: ./deploy.sh status"
    echo "  2. SSH to controller: ./deploy.sh ssh"
}

cmd_destroy() {
    log_header "Destroying CESM Cluster"
    load_config
    show_config

    # Check if deployment exists
    if [ ! -d "${DEPLOYMENT_DIR}" ]; then
        log_error "Deployment not found: ${DEPLOYMENT_DIR}"
        exit 1
    fi

    if [ "${FORCE:-}" = "true" ]; then
        log_warn "Destroying all cluster resources (--force)..."
    else
        log_warn "This will destroy all cluster resources!"
        read -p "Are you sure? (y/N) " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            log_info "Aborted"
            exit 0
        fi
    fi

    log_info "Destroying cluster..."
    # A failed destroy must fail the command (#267). It must also NOT be followed
    # by the bucket sweep: after a partial destroy the slurm-* bucket still feeds
    # surviving VMs (the controller unzips its scripts from it on every boot).
    local rc=0
    gcluster destroy "${DEPLOYMENT_DIR}" --auto-approve || rc=$?
    if [ "$rc" -ne 0 ]; then
        log_error "gcluster destroy failed (exit ${rc}) — the cluster may be partially destroyed."
        log_error "Re-run './deploy.sh destroy' (it is idempotent) after fixing the cause."
        log_error "The ephemeral-bucket sweep was skipped; if the state is truly lost and no"
        log_error "VMs remain, run './deploy.sh sweep' explicitly."
        exit "$rc"
    fi
    log_info "Cluster destroyed"

    # gcluster's state lives in the shared GCS backend (#92), so the destroy above
    # normally deletes the ephemeral buckets itself. This sweep is belt-and-braces
    # for anything it left behind; its failures are reported, not swallowed.
    if ! sweep_ephemeral_buckets; then
        log_error "Cluster destroyed, but the ephemeral-bucket sweep did not complete (see above)."
        exit 1
    fi
}

# Delete the deployment's leftover ephemeral buckets (startup-scripts, slurm
# files), found by the ghpc_deployment label. The persistent CESM data/output
# bucket carries no ghpc_* labels, so it can never match. Returns non-zero if the
# listing fails or any bucket could not be removed.
sweep_ephemeral_buckets() {
    local listing failed=() bucket_url
    log_info "Sweeping leftover ephemeral buckets (ghpc_deployment=${DEPLOYMENT_NAME})..."
    if ! listing=$(gcloud storage buckets list --project="${PROJECT_ID}" \
        --filter="labels.ghpc_deployment=${DEPLOYMENT_NAME}" \
        --format="value(storage_url)"); then
        log_error "Could not list buckets to sweep."
        return 1
    fi
    for bucket_url in $listing; do
        log_warn "  Removing orphaned ephemeral bucket: ${bucket_url}"
        gcloud storage rm --recursive "${bucket_url}" || failed+=("${bucket_url}")
    done
    if [ ${#failed[@]} -gt 0 ]; then
        log_error "Could not remove: ${failed[*]}"
        return 1
    fi
    log_info "Ephemeral bucket sweep complete"
}

# Explicit recovery for orphaned buckets when gcluster's state is lost. Refuses
# while any VM of the deployment still exists, since those VMs depend on them.
cmd_sweep() {
    log_header "Sweeping Orphaned Ephemeral Buckets"
    load_config
    local instances
    if ! instances=$(gcloud compute instances list --project="${PROJECT_ID}" \
        --filter="labels.ghpc_deployment=${DEPLOYMENT_NAME}" \
        --format="value(name)"); then
        log_error "Could not list instances; refusing to sweep."
        exit 1
    fi
    if [ -n "$instances" ]; then
        log_error "Refusing to sweep: these VMs of ${DEPLOYMENT_NAME} still exist and use the buckets:"
        echo "$instances" | sed 's/^/  - /'
        log_error "Destroy the cluster first ('./deploy.sh destroy')."
        exit 1
    fi
    if [ "${FORCE:-}" != "true" ]; then
        read -p "Delete all buckets labelled ghpc_deployment=${DEPLOYMENT_NAME}? (y/N) " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            log_info "Aborted"
            exit 0
        fi
    fi
    sweep_ephemeral_buckets || exit 1
}

cmd_status() {
    log_header "Cluster Status"
    load_config

    echo "Checking cluster instances..."
    echo ""

    # List instances with cesm-cluster label
    gcloud compute instances list \
        --filter="labels.slurm_cluster_name=${DEPLOYMENT_NAME}" \
        --format="table(name,zone,machineType.basename(),status,networkInterfaces[0].networkIP)" \
        --project="${PROJECT_ID}"

    echo ""
    echo "Checking Managed Lustre..."
    gcloud lustre instances list \
        --location="${ZONE}" \
        --project="${PROJECT_ID}" \
        --format="table(name,state,capacityGib,network)" 2>/dev/null || echo "No Managed Lustre instances found"
}

cmd_ssh() {
    log_header "SSH to Controller"
    load_config

    # Find controller node
    CONTROLLER_NODE=$(gcloud compute instances list \
        --filter="labels.slurm_cluster_name=${DEPLOYMENT_NAME} AND name~controller" \
        --format="value(name)" \
        --project="${PROJECT_ID}" \
        | head -n1)

    if [ -z "${CONTROLLER_NODE}" ]; then
        log_error "Controller not found for cluster: ${DEPLOYMENT_NAME}"
        exit 1
    fi

    log_info "Connecting to ${CONTROLLER_NODE}..."
    gcloud compute ssh "${CONTROLLER_NODE}" \
        --zone="${ZONE}" \
        --project="${PROJECT_ID}" \
        --tunnel-through-iap
}

cmd_help() {
    cat << 'EOF'
CESM Cluster Deployment Script

Usage: ./deploy.sh <command>

Commands:
  create   Generate Terraform configuration from blueprint
  deploy   Deploy the cluster to GCP
  destroy  Destroy the cluster and all resources
  sweep    Remove orphaned ephemeral buckets (only once no cluster VMs remain)
  status   Show cluster status
  ssh      SSH to the controller via IAP
  help     Show this help message

Configuration:
  Environment variables or terraform.tfvars:
    PROJECT_ID       GCP project ID (required)
    REGION           GCP region (required)
    ZONE             GCP zone (required)
    DEPLOYMENT_NAME  Cluster name (default: cesm-cluster)

Examples:
  # Create and deploy a cluster
  export PROJECT_ID=my-project
  ./deploy.sh create
  ./deploy.sh deploy

  # Check status and connect
  ./deploy.sh status
  ./deploy.sh ssh

  # Cleanup
  ./deploy.sh destroy
EOF
}

# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

main() {
    check_prerequisites

    local command="${1:-help}"

    case "$command" in
        create)
            cmd_create
            ;;
        deploy)
            cmd_deploy
            ;;
        destroy)
            cmd_destroy
            ;;
        sweep)
            cmd_sweep
            ;;
        status)
            cmd_status
            ;;
        ssh)
            cmd_ssh
            ;;
        help|--help|-h)
            cmd_help
            ;;
        *)
            log_error "Unknown command: $command"
            echo ""
            cmd_help
            exit 1
            ;;
    esac
}

main "$@"
