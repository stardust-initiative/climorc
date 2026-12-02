#!/bin/bash
# =============================================================================
# Sync CESM Input Data from Cloud Storage
# =============================================================================
# Syncs CESM input data between cloud storage and shared storage.
# This script is installed as /usr/local/bin/sync-input on both AWS and GCP
# clusters. It auto-detects the cloud provider and uses the appropriate
# storage backend (S3 or GCS).
#
# Default (download): pull cached input from the bucket -> /shared/cesm/inputdata
#   (run before case.build to avoid downloading from NCAR).
# --upload: push /shared/cesm/inputdata -> the bucket (incremental, additive),
#   so input a run pulled from NCAR is cached for future clusters/reruns. This
#   is invoked automatically by sync-cesm-data after a run.
#
# Usage: sync-input [-b BUCKET] [--upload] [--force]
# =============================================================================

set -eo pipefail

# ---------------------------------------------------------------------------
# Cloud provider detection
# ---------------------------------------------------------------------------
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

CLOUD_PROVIDER="${CLOUD_PROVIDER:-$(detect_cloud_provider)}"

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
if [ "${CLOUD_PROVIDER}" != "aws" ] && [ "${CLOUD_PROVIDER}" != "gcp" ]; then
    echo "ERROR: Unable to detect cloud provider (aws or gcp)."
    echo "Set CESM_INPUT_BUCKET explicitly if running outside a cloud instance."
    exit 1
fi

# Each cluster uses ITS OWN input bucket, provided by the deployment via
# CESM_INPUT_BUCKET (Ansible: /etc/profile.d/cesm-bucket.sh) or with -b. We
# deliberately do NOT fall back to a hardcoded bucket: a missing value must
# fail loudly (see the guard after argument parsing) rather than silently
# reading from / caching to another cluster's (e.g. prod) bucket.
INPUT_BUCKET="${CESM_INPUT_BUCKET:-}"

LOCAL_PATH="${CESM_INPUT_ROOT:-/shared/cesm/inputdata}"
LOG_DIR="${CESM_DATA_ROOT:-/shared/cesm}/logs"
LOG_FILE="${LOG_DIR}/sync-input-$(date +%Y%m%d-%H%M%S).log"

# ---------------------------------------------------------------------------
# Parse arguments
# ---------------------------------------------------------------------------
FORCE=false
DIRECTION=download
while [[ $# -gt 0 ]]; do
    case $1 in
        -b|--bucket)
            INPUT_BUCKET="$2"
            shift 2
            ;;
        -u|--upload)
            DIRECTION=upload
            shift
            ;;
        -f|--force)
            FORCE=true
            shift
            ;;
        -h|--help)
            echo "Usage: sync-input [-b BUCKET] [--upload] [--force]"
            echo ""
            echo "Syncs CESM input data between cloud storage and"
            echo "/shared/cesm/inputdata/."
            echo ""
            echo "Options:"
            echo "  -b, --bucket BUCKET  Cloud storage bucket URL"
            echo "  -u, --upload         Push local inputdata TO the bucket"
            echo "                       (cache it); default is to download FROM it"
            echo "  -f, --force          Force re-sync even if data exists (download)"
            echo "  -h, --help           Show this help message"
            echo ""
            echo "Detected cloud provider: ${CLOUD_PROVIDER}"
            echo "Input bucket: ${INPUT_BUCKET:-(set via CESM_INPUT_BUCKET or -b)}"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            echo "Use -h for help"
            exit 1
            ;;
    esac
done

# Never guess a bucket: refuse to proceed without an explicit one so we can't
# silently read from / cache to another cluster's bucket. Resolved order is
# -b > CESM_INPUT_BUCKET (normally from /etc/profile.d/cesm-bucket.sh).
if [ -z "${INPUT_BUCKET}" ]; then
    echo "ERROR: No input bucket configured for this cluster." >&2
    echo "  Expected CESM_INPUT_BUCKET to be set (normally by /etc/profile.d/cesm-bucket.sh)," >&2
    echo "  or pass an explicit bucket with -b gs://my-bucket/input (or s3://my-bucket/...)." >&2
    echo "  Note: 'sudo' and cron do not load the login environment, so CESM_INPUT_BUCKET" >&2
    echo "  may be unset there — pass -b explicitly in that case." >&2
    exit 1
fi

# ---------------------------------------------------------------------------
# Setup directories
# ---------------------------------------------------------------------------
mkdir -p "${LOCAL_PATH}"
mkdir -p "${LOG_DIR}"

echo "================================================"
if [ "${DIRECTION}" = upload ]; then
    echo "Caching CESM Input Data (upload)"
else
    echo "Syncing CESM Input Data (download)"
fi
echo "================================================"
echo ""
echo "Cloud:       ${CLOUD_PROVIDER}"
if [ "${DIRECTION}" = upload ]; then
    echo "Source:      ${LOCAL_PATH}"
    echo "Destination: ${INPUT_BUCKET}"
else
    echo "Source:      ${INPUT_BUCKET}"
    echo "Destination: ${LOCAL_PATH}"
fi
echo "Log file:    ${LOG_FILE}"
echo ""

# ---------------------------------------------------------------------------
# Check if data already exists (download only — upload is always additive)
# ---------------------------------------------------------------------------
if [ "${DIRECTION}" = download ] && [ -d "${LOCAL_PATH}/atm" ] && [ "${FORCE}" = false ]; then
    echo "Input data directory already contains data."
    echo "Use --force to re-sync."
    echo ""
    du -sh "${LOCAL_PATH}" 2>/dev/null || true
    exit 0
fi

# ---------------------------------------------------------------------------
# AWS-specific pre-sync checks (download only — these decide whether to pull)
# ---------------------------------------------------------------------------
if [ "${CLOUD_PROVIDER}" = "aws" ] && [ "${DIRECTION}" = download ]; then
    # Extract the base bucket URL (e.g. s3://my-cesm-data from s3://my-cesm-data/cesm-input)
    S3_BASE_BUCKET=$(echo "${INPUT_BUCKET}" | grep -oP 's3://[^/]+')

    echo "Checking S3 access..."
    if ! aws s3 ls "${S3_BASE_BUCKET}" &>/dev/null; then
        echo "ERROR: Cannot access S3 bucket ${S3_BASE_BUCKET}"
        echo "Check your AWS credentials and bucket permissions."
        exit 1
    fi

    echo "Checking for cached input data..."
    INPUT_COUNT=$(aws s3 ls "${INPUT_BUCKET}/" --recursive 2>/dev/null | wc -l || echo "0")

    if [[ "$INPUT_COUNT" -eq 0 ]]; then
        echo "No cached input data found in cloud storage."
        echo "It will be downloaded from NCAR during case.build/case.submit and"
        echo "then cached to the bucket automatically when you run sync-cesm-data."
        exit 0
    fi

    echo "Found cached input data (~${INPUT_COUNT} files). Starting sync..."
    echo ""
fi

# ---------------------------------------------------------------------------
# Perform sync
# ---------------------------------------------------------------------------
echo "Starting sync... (this may take a while)"
echo ""

START_TIME=$(date +%s)

# Upload and download are both additive (no --delete): we never remove cached
# input from the bucket or local files not present at the other end.
if [ "${DIRECTION}" = upload ]; then
    SRC="${LOCAL_PATH}/"; DST="${INPUT_BUCKET}/"
else
    SRC="${INPUT_BUCKET}/"; DST="${LOCAL_PATH}/"
fi

# `set -e` is lifted around the transfer so a failure reaches the reporting block
# below instead of aborting the script mid-pipeline. It also made `$?` here always
# 0 (the script could not survive a non-zero status to read it), which left the
# failure branch unreachable — PIPESTATUS[0] reads the transfer, not tee.
#
# -x '.*/$' skips zero-byte "directory placeholder" objects. They cannot be
# written to a local filesystem, so gsutil counts them as failed copies and exits
# 1 on an otherwise complete sync — a "1 file failed" that is known and harmless.
#
# That pattern cannot catch the placeholder at the *prefix root* (the `input/`
# object itself): -x matches each name relative to the source root, and for that
# object the relative name is empty, so nothing matches. gsutil still tries to
# write it, fails with "InvalidUrlError: Invalid destination path: <dir>/", and
# takes the exit status with it — which is why every download still ended in
# "Sync failed with status 1" with the data fully transferred.
#
# So the status is reconciled against the log below: a non-zero exit whose every
# reported failure is that placeholder error is a success, and says so. Callers
# branch on this exit code, so it has to mean what it says.
set +e
if [ "${CLOUD_PROVIDER}" = "aws" ]; then
    aws s3 sync "${SRC}" "${DST}" --only-show-errors 2>&1 | tee "${LOG_FILE}"
else
    gsutil -m rsync -r -x '.*/$' "${SRC}" "${DST}" 2>&1 | tee "${LOG_FILE}"
fi
SYNC_STATUS=${PIPESTATUS[0]}
set -e

# Reconcile a non-zero status against what actually failed (see above). gsutil
# reports "CommandException: N files/objects could not be copied/removed."; if at
# least N of the failures are directory-placeholder errors, nothing real failed.
PLACEHOLDERS_SKIPPED=0
if [ "${SYNC_STATUS}" -ne 0 ] && [ -f "${LOG_FILE}" ]; then
    # `|| true`: with no match the pipeline exits non-zero, which under `set -e`
    # would abort the script here instead of reporting the failure below.
    FAILED_COUNT=$(grep -oE 'CommandException: [0-9]+ files?/objects? could not be' "${LOG_FILE}" \
        | grep -oE '[0-9]+' | tail -1 || true)
    PLACEHOLDER_COUNT=$(grep -c 'InvalidUrlError: Invalid destination path' "${LOG_FILE}" || true)
    if [ -n "${FAILED_COUNT}" ] && [ "${PLACEHOLDER_COUNT}" -ge "${FAILED_COUNT}" ]; then
        PLACEHOLDERS_SKIPPED="${PLACEHOLDER_COUNT}"
        SYNC_STATUS=0
    fi
fi

END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))

echo ""
if [ ${SYNC_STATUS} -eq 0 ]; then
    echo "================================================"
    echo "Sync Complete"
    echo "================================================"
    echo ""
    echo "Duration: ${DURATION}s"
    if [ "${PLACEHOLDERS_SKIPPED}" -gt 0 ]; then
        echo "Skipped ${PLACEHOLDERS_SKIPPED} directory placeholder object(s) — expected, not an error."
    fi
    if [ "${DIRECTION}" = upload ]; then
        echo "Input data cached to: ${INPUT_BUCKET}"
    else
        # Best-effort: make anything this sync created writable by the next user.
        #
        # Not fatal, and deliberately so. Only the OWNER of a file may chmod it, so on a
        # shared tree this always fails on somebody else's files -- including the
        # directory itself, owned by `ubuntu`. Under OS Login every scientist is their
        # own POSIX user, so `sync-input` exited 1 for all of them, after a successful
        # sync, with "Operation not permitted" as the only clue.
        #
        # The access this was reaching for is already guaranteed: /shared/cesm carries
        # POSIX default ACLs so new files are group-writable by construction (#95/#120).
        # Same idiom as init_cesm.sh, which has always tolerated this.
        chmod -R a+rwX "${LOCAL_PATH}" 2>/dev/null || true
        echo "Input data available at: ${LOCAL_PATH}"
        echo ""
        du -sh "${LOCAL_PATH}"
        echo ""
        echo "You can now run case.build and case.submit."
    fi
else
    echo "================================================"
    echo "Sync failed with status ${SYNC_STATUS}"
    echo "================================================"
    echo "Check log file: ${LOG_FILE}"
    exit ${SYNC_STATUS}
fi
