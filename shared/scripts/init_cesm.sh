#!/bin/bash
# =============================================================================
# CESM Initialization Script (AWS + GCP)
# =============================================================================
# Stub boot script: waits for shared storage, creates the /shared/cesm tree,
# installs CESM (setup_cesm.sh) and, on AWS, mounts the data bucket via s3fs.
# Everything else (operator scripts, CIME configs, env, observability) is
# installed by Ansible after the cluster is up (#94).
#
# Delivery: GCP bakes it into the image (/opt/cesm/setup/init_cesm.sh); AWS
# fetches it from S3 via ParallelCluster's OnNodeConfigured action.
#
# Idempotent: re-running skips the CESM clone if it's already installed.
#
# Usage: init_cesm.sh [bucket_name]
#   bucket_name: Cloud storage bucket (without s3:// or gs:// prefix), passed by the
#   deployment (AWS: the OnNodeConfigured arg; GCP: $1 or $GCS_SCRIPTS_BUCKET). There
#   is no fallback bucket or region: without one the S3 mount is skipped, loudly.
#
# NOTE: This script intentionally does NOT use set -e, so that cluster creation
# succeeds even if CESM setup has issues. CESM can be set up manually later.
# =============================================================================

# ======================================================================
# Cloud provider detection
# ======================================================================
detect_cloud_provider() {
    if [ -d "/opt/amazon" ]; then
        echo "aws"
    elif curl -s --connect-timeout 1 -H "Metadata-Flavor: Google" http://169.254.169.254/computeMetadata/v1/ &>/dev/null 2>&1; then
        echo "gcp"
    elif curl -s --connect-timeout 1 http://169.254.169.254/latest/meta-data/ &>/dev/null 2>&1; then
        echo "aws"
    else
        echo "unknown"
    fi
}

CLOUD_PROVIDER=$(detect_cloud_provider)

# ======================================================================
# Configuration
# ======================================================================
# One EC2 instance-metadata read, with a fresh IMDSv2 token each time (ParallelCluster
# instances accept only v2, and a token outlives no CESM install); v1 if no token.
imds_get() {
    local token
    token=$(curl -sf -X PUT --connect-timeout 2 -H "X-aws-ec2-metadata-token-ttl-seconds: 60" \
        http://169.254.169.254/latest/api/token 2>/dev/null || true)
    curl -sf --connect-timeout 2 ${token:+-H "X-aws-ec2-metadata-token: ${token}"} \
        "http://169.254.169.254/latest/meta-data/$1" 2>/dev/null || true
}

if [[ "$CLOUD_PROVIDER" == "aws" ]]; then
    BUCKET="${1:-}"
    AWS_REGION=$(imds_get placement/region)
    CESM_MACHINE="aws-pcluster"
elif [[ "$CLOUD_PROVIDER" == "gcp" ]]; then
    BUCKET="${1:-${GCS_SCRIPTS_BUCKET:-}}"
    CESM_MACHINE="gcp-cluster-toolkit"
else
    echo "[$(date)] ERROR: Could not detect cloud provider (aws or gcp)."
    echo "[$(date)] Exiting without initializing CESM."
    exit 0
fi

SHARED_MOUNT="/shared"
CESM_DATA_ROOT="${SHARED_MOUNT}/cesm"
SCRIPTS_DIR="${CESM_DATA_ROOT}/scripts"

# STUB boot: create the /shared/cesm directory tree and install CESM
# (setup_cesm.sh), then stop. The Ansible config layer (cesm-common,
# cesm-helpers, cesm-cime-config, observability-*) installs the operator
# scripts, CIME configs, /etc/profile.d env, and observability after the
# cluster is up. The pre-Ansible legacy bootstrap (script-mirror download +
# checksum verification + inline host config) was removed in #94.

LOG_FILE=/var/log/cesm-init.log
exec > >(tee -a $LOG_FILE) 2>&1

echo "[$(date)] ======================================"
echo "[$(date)] Starting CESM initialization..."
echo "[$(date)] Cloud:     $CLOUD_PROVIDER"
echo "[$(date)] Bucket:    $BUCKET"
echo "[$(date)] ======================================"

# ======================================================================
# Wait for shared storage
# ======================================================================
WAIT_SECONDS=120
echo "[$(date)] Waiting for ${SHARED_MOUNT} to be mounted (max ${WAIT_SECONDS}s)..."
while [ ! -d ${SHARED_MOUNT} ] && [ $WAIT_SECONDS -gt 0 ]; do
    echo "[$(date)] ${SHARED_MOUNT} not yet mounted, waiting..."
    sleep 5
    WAIT_SECONDS=$((WAIT_SECONDS - 5))
done

if [ ! -d ${SHARED_MOUNT} ]; then
    echo "[$(date)] WARNING: ${SHARED_MOUNT} is not mounted after waiting."
    echo "[$(date)] CESM setup skipped. Run manually after storage is available:"
    echo "[$(date)]   sudo /opt/cesm/setup/init_cesm.sh"
    exit 0  # Exit successfully so cluster creation completes
fi

echo "[$(date)] ${SHARED_MOUNT} is mounted"

# ======================================================================
# Create directories and set ownership
# ======================================================================
# On a fresh Lustre filesystem, /shared is owned by root. Create the CESM
# directory tree and hand ownership to the CESM user BEFORE downloading
# scripts or running setup_cesm.sh (which runs as the CESM user).
CESM_USER="ubuntu"
if [[ "$CLOUD_PROVIDER" == "gcp" ]]; then
    CESM_USER=$(logname 2>/dev/null || echo "root")
fi

mkdir -p ${SCRIPTS_DIR}
mkdir -p ${CESM_DATA_ROOT}/{cases,output,archive,bld_cases,inputdata,tmp,logs,cime_config,custom-data}
# Non-recursive chown of just the top-level dirs we may have just created.
# A `chown -R` on ${CESM_DATA_ROOT} walks every file in /shared/cesm — on a
# populated FSx Lustre with cached input data + accumulated case outputs, that
# takes 8+ minutes per call and blows past the 30-min head-node bootstrap
# timeout. Files inside these dirs are already owned correctly from their
# creator (setup_cesm, the CESM user, etc.) and don't need touching.
chown ${CESM_USER}:${CESM_USER} ${CESM_DATA_ROOT} ${SCRIPTS_DIR}
chown ${CESM_USER}:${CESM_USER} ${CESM_DATA_ROOT}/{cases,output,archive,bld_cases,inputdata,tmp,logs,cime_config,custom-data} 2>/dev/null || true

# ======================================================================
# Multi-user permissions for shared working dirs (issue #95)
# ======================================================================
# OS Login (GCP) / ParallelCluster (AWS) give each user their own primary
# group, so a dir one user creates under these trees (umask -> 0775) locks out
# everyone else. A one-shot `chmod` drifts the moment the next user repopulates
# the tree (e.g. sync-input, or a build's check_input_data). The durable fix is
# a POSIX *default ACL* (rwx for group + other): the filesystem applies it to
# every new file/subdir regardless of the creator's umask, and it propagates
# into new subdirs automatically. Set it NON-recursively on the top-level dirs
# only — inheritance covers all future subtrees, so we never pay a recursive
# metadata walk over the populated Lustre tree at boot. The sticky bit (1777,
# like /tmp) lets any user add files but only the owner remove their own.
# Runs in BOTH stub and legacy modes, on BOTH clouds — this is the line of
# defense that keeps the tree multi-user-writable on every boot.
echo "[$(date)] Setting multi-user permissions on shared working dirs..."
for _d in cases output archive bld_cases inputdata tmp logs; do
    _dir="${CESM_DATA_ROOT}/${_d}"
    [ -d "${_dir}" ] || continue
    chmod 1777 "${_dir}" 2>/dev/null || true
    if command -v setfacl >/dev/null 2>&1; then
        setfacl -d -m u::rwx -m g::rwx -m o::rwx -m m::rwx "${_dir}" 2>/dev/null || true
    fi
done
if ! command -v setfacl >/dev/null 2>&1; then
    echo "[$(date)] WARNING: setfacl not found; new subdirs may lose multi-user write. Install the 'acl' package."
fi


# ======================================================================
# Ensure setup_cesm.sh is available for the CESM install below.
# In stub mode it was not downloaded above, so stage it from the baked
# image copy at /opt/cesm/setup/setup_cesm.sh.
# ======================================================================
if [ ! -f "${SCRIPTS_DIR}/setup_cesm.sh" ] && [ -f /opt/cesm/setup/setup_cesm.sh ]; then
    # Owned by the CESM user: on AWS setup_cesm.sh runs as that user, and its final
    # `chown -R` over CESM_DATA_ROOT cannot take a root-owned file (a fresh AWS
    # cluster failed its create on exactly this file).
    install -m 755 -o "${CESM_USER}" -g "${CESM_USER}" /opt/cesm/setup/setup_cesm.sh "${SCRIPTS_DIR}/setup_cesm.sh"
    echo "[$(date)] Staged setup_cesm.sh from baked image"
fi

# ======================================================================
# AWS-only: Enable Slurm node sharing (OverSubscribe=YES)
# ======================================================================
# ParallelCluster defaults to OverSubscribe=EXCLUSIVE, which prevents
# multiple jobs from sharing a node. Since CESM jobs often use fewer
# tasks than the total cores on a node, we enable oversubscription so
# Slurm can pack multiple jobs onto the same node.
# ParallelCluster denylists OverSubscribe in CustomSlurmSettings, so we
# must apply it post-boot via scontrol.
if [[ "$CLOUD_PROVIDER" == "aws" ]]; then
    echo "[$(date)] Enabling node sharing (OverSubscribe=YES) on all partitions..."
    for partition in $(scontrol show partition -o 2>/dev/null | grep -oP 'PartitionName=\K\S+'); do
        scontrol update PartitionName="$partition" OverSubscribe=YES 2>/dev/null && \
            echo "[$(date)]   $partition: OverSubscribe=YES" || \
            echo "[$(date)]   WARNING: Could not update $partition"
    done
fi

# ======================================================================
# Install CESM (idempotent)
# ======================================================================
if [ -d ${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5/cime/scripts ]; then
    echo "[$(date)] CESM is already installed; skipping install."
    # Intentionally NOT recursive-chmodding the populated subtrees here. Those
    # dirs already have correct permissions from the first install; re-applying
    # on every boot is recursive metadata I/O across millions of files on FSx
    # Lustre, which can exceed the 30-min head-node bootstrap timeout when a
    # head node is replaced on a long-lived cluster. Only the
    # top-level dirs we just touched (which already got non-recursive chowns
    # above) need permission changes here, and they're already correct.
    echo "[$(date)] CESM initialization complete (CESM already installed)"
else
    # Remove incomplete installation if exists
    if [ -d ${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5 ]; then
        echo "[$(date)] Found incomplete CESM installation, removing..."
        rm -rf ${CESM_DATA_ROOT}/CESM2.1.5/CESM2.1.5 || echo "[$(date)] WARNING: Failed to remove"
    fi

    echo "[$(date)] Installing CESM 2.1.5 on shared storage..."

    export CESM_DATA_ROOT
    export CESM_MACHINE

    CESM_SETUP_FAILED=0
    if [[ "$CLOUD_PROVIDER" == "aws" ]]; then
        # AWS: run as ubuntu user (ParallelCluster default user)
        SETUP_CMD=(sudo -u ubuntu "${SCRIPTS_DIR}/setup_cesm.sh")
    else
        # GCP: run directly (OS Login manages users)
        SETUP_CMD=("${SCRIPTS_DIR}/setup_cesm.sh")
    fi
    if "${SETUP_CMD[@]}"; then
        echo "[$(date)] CESM setup complete!"
        rm -f "${CESM_DATA_ROOT}/CESM_INSTALL_FAILED" 2>/dev/null || true
    else
        EXIT_CODE=$?
        CESM_SETUP_FAILED=1
        # Fail loudly + leave a sentinel. A failed setup_cesm.sh (most often
        # checkout_externals dying on the NCAR svn cert, #138) leaves an
        # INCOMPLETE CESM tree that otherwise only blows up later at case.build.
        # Do NOT let init_cesm report "complete" over a broken install (#141).
        {
            echo "setup_cesm.sh FAILED (exit ${EXIT_CODE}) at $(date) — CESM install is INCOMPLETE"
            echo "re-run: ${SETUP_CMD[*]}"
        } | tee "${CESM_DATA_ROOT}/CESM_INSTALL_FAILED" >&2
    fi

    # Fix permissions — granular per-directory approach
    echo "[$(date)] Setting permissions for shared CESM directories..."
    chmod -R a+rwX ${CESM_DATA_ROOT}/cases 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/output 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/archive 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/bld_cases 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/inputdata 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/tmp 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/scripts 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/logs 2>/dev/null || true
    chmod -R a+rwX ${CESM_DATA_ROOT}/custom-data 2>/dev/null || true
    # CESM source tree needs to be writable for apply-cesm-mods
    chmod -R a+rwX ${CESM_DATA_ROOT}/CESM2.1.5 2>/dev/null || true
fi

# ======================================================================
# AWS-only: Mount S3 output bucket for analysis access
# ======================================================================
if [[ "$CLOUD_PROVIDER" == "aws" ]]; then
    echo "[$(date)] Setting up S3 output bucket mount..."

    S3_MOUNT_POINT="/home/ubuntu/cesm-output"

    # Install s3fs if not already installed
    if ! command -v s3fs &> /dev/null; then
        echo "[$(date)] Installing s3fs..."
        apt-get update -qq
        apt-get install -y -qq s3fs
    fi

    # Enable user_allow_other in fuse.conf
    if ! grep -q "^user_allow_other" /etc/fuse.conf 2>/dev/null; then
        echo "[$(date)] Enabling user_allow_other in /etc/fuse.conf..."
        sed -i 's/#user_allow_other/user_allow_other/' /etc/fuse.conf
        grep -q "^user_allow_other" /etc/fuse.conf || echo "user_allow_other" >> /etc/fuse.conf
    fi

    # Create mount directory
    mkdir -p "$S3_MOUNT_POINT"
    chown ubuntu:ubuntu "$S3_MOUNT_POINT"

    if command -v s3fs &> /dev/null; then
        echo "[$(date)] s3fs is installed, mounting S3 bucket..."

        IAM_ROLE=$(imds_get iam/security-credentials/)
        if [ -z "$IAM_ROLE" ]; then
            echo "[$(date)] WARNING: Could not get IAM role from instance metadata"
            IAM_ROLE="auto"
        else
            echo "[$(date)] Using IAM role: $IAM_ROLE"
        fi

        echo "[$(date)] Using region: ${AWS_REGION:-<unknown>}"

        if [ -z "$BUCKET" ] || [ -z "$AWS_REGION" ]; then
            echo "[$(date)] WARNING: no bucket argument or no region from instance metadata; skipping the S3 mount."
        elif s3fs "$BUCKET" "$S3_MOUNT_POINT" \
            -o iam_role="$IAM_ROLE" \
            -o url="https://s3.${AWS_REGION}.amazonaws.com" \
            -o endpoint="$AWS_REGION" \
            -o allow_other \
            -o umask=0022; then
            echo "[$(date)] S3 bucket mounted at $S3_MOUNT_POINT"

            FSTAB_ENTRY="$BUCKET $S3_MOUNT_POINT fuse.s3fs _netdev,iam_role=${IAM_ROLE},url=https://s3.${AWS_REGION}.amazonaws.com,endpoint=${AWS_REGION},allow_other,umask=0022 0 0"
            if ! grep -q "$BUCKET $S3_MOUNT_POINT" /etc/fstab; then
                echo "$FSTAB_ENTRY" >> /etc/fstab
                echo "[$(date)] Added S3 mount to /etc/fstab"
            fi
        else
            echo "[$(date)] WARNING: Failed to mount S3 bucket."
        fi
    else
        echo "[$(date)] WARNING: s3fs not available."
    fi
fi

echo "[$(date)] =============================================="
if [ "${CESM_SETUP_FAILED:-0}" -ne 0 ]; then
    echo "[$(date)] CESM initialization FAILED — install is INCOMPLETE"
    echo "[$(date)] (sentinel: ${CESM_DATA_ROOT}/CESM_INSTALL_FAILED)"
    echo "[$(date)] The controller still starts, but real (non-X) cases will not"
    echo "[$(date)] build until the CESM checkout is completed. See #138 / #141."
    echo "[$(date)] =============================================="
    # Exit 0 on purpose, on both clouds. On GCP the exit code is ignored; on AWS this
    # is OnNodeConfigured, where non-zero fails and rolls back the whole cluster, and
    # the rollback deletes the logs that say why. A cluster with a sentinel can be
    # repaired in place (re-run setup_cesm.sh); a rolled-back one cannot.
    exit 0
fi
echo "[$(date)] CESM initialization complete!"
echo "[$(date)] =============================================="

exit 0
