#!/bin/bash
# =============================================================================
# Treat a dev cluster's data bucket as PERSISTENT across cluster teardown.
# =============================================================================
# GCP keeps the CESM data bucket OUTSIDE the gcluster cluster lifecycle (its own
# terraform state), so destroying a cluster never touches it. The AWS module
# bundles the bucket inside the cluster's terraform state, and the bucket carries
# `lifecycle { prevent_destroy = true }` (storage/main.tf) to protect real CESM
# output. The side effect: `terraform destroy` of a dev cluster is blocked by the
# whole plan, so `climorc aws cluster destroy <alias>-dev` can't complete (issue #104).
#
# This helper makes the dev lifecycle behave like GCP — the bucket and its data
# survive teardown and are reused on the next deploy:
#
#   detach    Before `terraform destroy`: remove the entire `module.storage`
#             subtree from state. Nothing in it is destroyed, so the bucket and
#             its data are left fully intact in AWS. The rest of the cluster then
#             destroys cleanly.
#
#   reattach  Before `terraform apply`: import the bucket IF it already exists.
#             It errors on re-create (BucketAlreadyOwnedByYou outside us-east-1).
#             Every other storage resource (s3 objects, versioning, encryption,
#             bucket policy) re-creates idempotently on apply, so only the bucket
#             needs importing.
#
# Usage: dev_persistent_storage.sh <detach|reattach> <deployment_dir>
# Reads bucket/region from <deployment_dir>/terraform.tfvars.
# AWS-only; GCP already separates the bucket so it has no equivalent gap.
# =============================================================================
set -euo pipefail

ACTION="${1:?usage: dev_persistent_storage.sh <detach|reattach> <deployment_dir>}"
DIR="${2:?usage: dev_persistent_storage.sh <detach|reattach> <deployment_dir>}"
TFVARS="${DIR}/terraform.tfvars"
[ -f "${TFVARS}" ] || { echo "error: ${TFVARS} not found" >&2; exit 1; }

# Pull a `key = "value"` string out of terraform.tfvars (ignores comments).
tfvar() {
    grep -E "^[[:space:]]*$1[[:space:]]*=" "${TFVARS}" \
        | sed -E 's/.*=[[:space:]]*"([^"]+)".*/\1/' | head -n1
}

# AWS_PROFILE, else the deployment's own aws_profile (what Terraform uses: climorc
# renders it from clusters.yaml and does not export AWS_PROFILE). Empty = the default
# credential chain (env/SSO/instance role). Without the profile, head-bucket fails
# for want of credentials and an existing bucket reads as missing, so apply then
# tries to create it and stops on BucketAlreadyOwnedByYou.
PROFILE="${AWS_PROFILE:-$(tfvar aws_profile || true)}"
PROFILE_FLAG=()
[ -n "${PROFILE}" ] && PROFILE_FLAG=(--profile "${PROFILE}")

BUCKET="$(tfvar s3_data_bucket)"
REGION="$(tfvar aws_region)"
[ -n "${REGION}" ] || { echo "ERROR: no aws_region in ${TFVARS}" >&2; exit 1; }

TF=(terraform -chdir="${DIR}")
STORAGE="module.cluster.module.storage"

# Not `... | grep -q`: under pipefail, grep exiting at the first match can SIGPIPE the
# producer and turn a match into a failure (SC2337).
in_state() { grep -qF "$1" < <("${TF[@]}" state list 2>/dev/null); }

case "${ACTION}" in
    detach)
        mapfile -t addrs < <("${TF[@]}" state list 2>/dev/null | grep -E '\.module\.storage\.' || true)
        if [ "${#addrs[@]}" -eq 0 ]; then
            echo "detach: no storage resources in state — nothing to preserve"
            exit 0
        fi
        echo "detach: removing ${#addrs[@]} storage resource(s) from state (bucket + data stay in AWS)"
        for addr in "${addrs[@]}"; do
            "${TF[@]}" state rm "${addr}"
        done
        ;;

    reattach)
        if [ -n "${BUCKET}" ] && aws s3api head-bucket --bucket "${BUCKET}" ${PROFILE_FLAG[@]+"${PROFILE_FLAG[@]}"} --region "${REGION}" 2>/dev/null; then
            if in_state "${STORAGE}.aws_s3_bucket.cesm_data"; then
                echo "reattach: bucket ${BUCKET} already in state"
            else
                echo "reattach: importing existing bucket ${BUCKET}"
                "${TF[@]}" import -input=false "${STORAGE}.aws_s3_bucket.cesm_data[0]" "${BUCKET}"
            fi
        else
            echo "reattach: bucket ${BUCKET:-<unset>} not found — apply will create it"
        fi
        ;;

    *)
        echo "error: unknown action '${ACTION}' (expected detach|reattach)" >&2
        exit 1
        ;;
esac
