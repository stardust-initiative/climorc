#!/bin/bash
# =============================================================================
# Sync CESM Case Output to Cloud Storage
# =============================================================================
# Uploads CESM case output to cloud storage (S3 or GCS) with metadata.
# Auto-detects cloud provider (AWS or GCP) and uses the appropriate CLI.
# This script is installed as /usr/local/bin/sync-cesm-data on all clusters.
#
# Folder naming convention:
#   output/runs/{TIMESTAMP}-{UUID}-cesm-{DESCRIPTION}/
#     metadata.json
#     archive/    - Archived model output (history, restarts, component logs)
#     output/     - Raw run output (before archiving)
#     case/       - Case configuration (xmls, scripts, CaseStatus)
#     logs/       - Timing and performance data
#
# Each sync creates a unique folder so previous runs are preserved.
#
# Usage:
#   cd /shared/cesm/cases/MY_CASE && sync-cesm-data -d "description"
#   sync-cesm-data -c MY_CASE -d "description"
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
# Output bucket
# ---------------------------------------------------------------------------
# Each cluster writes to ITS OWN bucket, provided by the deployment via
# CESM_OUTPUT_BUCKET (Ansible: /etc/profile.d/cesm-bucket.sh) or with -b.
# We deliberately do NOT fall back to a hardcoded bucket: a missing value must
# fail loudly (see the guard before DEST below) rather than silently writing to
# another cluster's (e.g. prod) bucket. Cross-bucket replication between
# clusters is handled separately by bucket-sync.
DEFAULT_BUCKET=""

# Configuration
CESM_DATA_ROOT="${CESM_DATA_ROOT:-/shared/cesm}"
# Which CESM version tree to sync from (side-by-side installs, #159). Defaults
# to 2.1.5 so single-version usage is unchanged; export CESM_VERSION=2.2.0 to
# sync a 2.2.0 case, whose output/archive live under /shared/cesm/CESM2.2.0/.
# (The cesm22 CIME machine scopes CIME_OUTPUT_ROOT/DOUT_S_ROOT to that tree.)
CESM_VERSION="${CESM_VERSION:-2.1.5}"
CESM_HOME="${CESM_DATA_ROOT}/CESM${CESM_VERSION}"
LOG_DIR="${CESM_DATA_ROOT}/logs"

# Parse arguments
CASE_NAME=""
DESCRIPTION=""
BUCKET_ARG=""
BATCH_FILE=""
BATCH_TIMESTAMP=""
BATCH_INDEX=""
DRY_RUN=false
MODE="sync"  # sync, verify, or cleanup
INCLUDE_CASES=false
CACHE_INPUT=true  # after a successful sync, push /shared/cesm/inputdata to the bucket
JSON_OUTPUT=false  # with --verify: emit a machine-readable JSON array instead of a table

print_usage() {
    echo "Usage: sync-cesm-data -d \"description\" [-c CASE_NAME] [-b BUCKET] [options]"
    echo "       sync-cesm-data -f FILE [-b BUCKET] [options]"
    echo "       sync-cesm-data --verify"
    echo "       sync-cesm-data --cleanup [--include-cases]"
    echo ""
    echo "Upload CESM case output to cloud storage."
    echo "If run from a CESM case directory, the case name is auto-detected."
    echo ""
    echo "Required arguments (single mode):"
    echo "  -d, --desc TEXT       Description of this run"
    echo ""
    echo "Required arguments (batch mode):"
    echo "  -f, --file FILE       CSV file with columns: case_name,description"
    echo ""
    echo "Optional arguments:"
    echo "  -c, --case CASE       Case name (auto-detected from current directory if omitted)"
    echo "  -b, --bucket BUCKET   Storage bucket (default: auto-detected per cloud)"
    echo ""
    echo "Options:"
    echo "  -n, --dry-run         Show what would be uploaded without doing it"
    echo "  --verify              Show sync status for all local cases"
    echo "  --json                With --verify: emit a JSON array instead of a table"
    echo "  --cleanup             Interactively clean up synced cases"
    echo "  --include-cases       With --cleanup: also remove case dir + build artifacts"
    echo "  --no-cache-input      Don't cache /shared/cesm/inputdata to the bucket after sync"
    echo "  -h, --help            Show this help message"
    echo ""
    echo "Example:"
    echo "  cd /shared/cesm/cases/my_case && sync-cesm-data -d \"5-day test run\""
    echo "  sync-cesm-data -c my_f2000_test -d \"5-day test run with new chemistry\""
    echo "  sync-cesm-data -f cases.csv -n"
    echo "  sync-cesm-data --verify"
    echo "  sync-cesm-data --cleanup"
}

while [[ $# -gt 0 ]]; do
    case $1 in
        -c|--case)
            CASE_NAME="$2"
            shift 2
            ;;
        -d|--desc|--description)
            DESCRIPTION="$2"
            shift 2
            ;;
        -b|--bucket)
            BUCKET_ARG="$2"
            shift 2
            ;;
        -f|--file)
            BATCH_FILE="$2"
            shift 2
            ;;
        --timestamp)
            BATCH_TIMESTAMP="$2"
            shift 2
            ;;
        --batch-index)
            BATCH_INDEX="$2"
            shift 2
            ;;
        -n|--dry-run)
            DRY_RUN=true
            shift
            ;;
        --verify)
            MODE="verify"
            shift
            ;;
        --cleanup)
            MODE="cleanup"
            shift
            ;;
        --json)
            JSON_OUTPUT=true
            shift
            ;;
        --include-cases)
            INCLUDE_CASES=true
            shift
            ;;
        --no-cache-input)
            CACHE_INPUT=false
            shift
            ;;
        -h|--help)
            print_usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            print_usage
            exit 1
            ;;
    esac
done

# Apply bucket override (CLI flag > env var > default)
BUCKET="${DEFAULT_BUCKET}"
if [ -n "${CESM_OUTPUT_BUCKET:-}" ]; then
    BUCKET="${CESM_OUTPUT_BUCKET}"
fi
if [ -n "${BUCKET_ARG}" ]; then
    BUCKET="${BUCKET_ARG}"
fi

# ---------------------------------------------------------------------------
# Verify / Cleanup modes
# ---------------------------------------------------------------------------
SYNC_META_FILE=".cesm-sync.json"

# Helper: get disk usage for a directory
dir_size() {
    if [ -d "$1" ]; then
        du -sh "$1" 2>/dev/null | cut -f1
    else
        echo "-"
    fi
}

if [ "$MODE" = "verify" ] || [ "$MODE" = "cleanup" ]; then
    CASES_DIR="${CESM_DATA_ROOT}/cases"
    OUTPUT_DIR="${CESM_HOME}/output"
    ARCHIVE_DIR="${CESM_HOME}/archive"
    BLD_DIR="${CESM_HOME}/bld_cases"

    if [ ! -d "$CASES_DIR" ]; then
        # --verify --json must always print a JSON list: cluster-teardown-check
        # treats anything else as a failed check (#266).
        if [ "$MODE" = "verify" ] && [ "$JSON_OUTPUT" = true ]; then
            echo "[]"
        else
            echo "No cases directory found at $CASES_DIR"
        fi
        exit 0
    fi

    LOCAL_CASES=$(ls -1 "$CASES_DIR" 2>/dev/null | sort)
    if [ -z "$LOCAL_CASES" ]; then
        if [ "$MODE" = "verify" ] && [ "$JSON_OUTPUT" = true ]; then
            echo "[]"
        else
            echo "No cases found in $CASES_DIR"
        fi
        exit 0
    fi

    if ! { [ "$MODE" = "verify" ] && [ "$JSON_OUTPUT" = true ]; }; then
        echo ""
        printf "%-40s %-8s %-10s %-10s %-10s  %s\n" "CASE" "SYNCED" "OUTPUT" "ARCHIVE" "BUILD" "LAST SYNC"
        printf "%-40s %-8s %-10s %-10s %-10s  %s\n" "----" "------" "------" "-------" "-----" "---------"
    fi

    SYNCED_LIST=()
    JSON_ENTRIES=()

    while IFS= read -r case_name; do
        [ -z "$case_name" ] && continue

        sync_file="${CASES_DIR}/${case_name}/${SYNC_META_FILE}"
        is_synced="no"
        last_sync="-"
        dest_path=""

        if [ -f "$sync_file" ]; then
            # Read the most recent sync entry
            last_sync=$(python3 -c "
import json
with open('${sync_file}') as f:
    d = json.load(f)
syncs = d.get('syncs', [])
if syncs:
    print(syncs[-1].get('timestamp', '-')[:19])
else:
    print('-')
" 2>/dev/null || echo "-")
            dest_path=$(python3 -c "
import json
with open('${sync_file}') as f:
    d = json.load(f)
syncs = d.get('syncs', [])
if syncs:
    print(syncs[-1].get('dest', ''))
" 2>/dev/null || echo "")

            if [ -n "$dest_path" ]; then
                is_synced="YES"
            fi
        fi

        output_size=$(dir_size "${OUTPUT_DIR}/${case_name}")
        archive_size=$(dir_size "${ARCHIVE_DIR}/${case_name}")
        bld_size=$(dir_size "${BLD_DIR}/${case_name}")

        if [ "$MODE" = "verify" ] && [ "$JSON_OUTPUT" = true ]; then
            # synced is a JSON boolean; the table's "YES"/"no" maps to true/false.
            synced_bool="false"
            [ "$is_synced" = "YES" ] && synced_bool="true"
            # Encoded by python3, not string-spliced: a case name is arbitrary text.
            JSON_ENTRIES+=("$(python3 -c '
import json, sys
case, synced, out, arch, bld, last = sys.argv[1:]
print(json.dumps({"case": case, "synced": synced == "true", "output_size": out,
                  "archive_size": arch, "build_size": bld, "last_sync": last},
                 separators=(",", ":")))
' "$case_name" "$synced_bool" "$output_size" "$archive_size" "$bld_size" "$last_sync")")
        else
            printf "%-40s %-8s %-10s %-10s %-10s  %s\n" \
                "$case_name" "$is_synced" "$output_size" "$archive_size" "$bld_size" "$last_sync"
        fi

        if [ "$is_synced" = "YES" ]; then
            SYNCED_LIST+=("$case_name")
        fi
    done <<< "$LOCAL_CASES"

    if [ "$MODE" = "verify" ]; then
        if [ "$JSON_OUTPUT" = true ]; then
            # Single-line JSON array (one object per case) for machine consumers.
            IFS=,; echo "[${JSON_ENTRIES[*]}]"; unset IFS
        else
            echo ""
            echo "${#SYNCED_LIST[@]} of $(echo "$LOCAL_CASES" | wc -l) case(s) have been synced."
        fi
        exit 0
    fi

    echo ""

    # Cleanup mode
    if [ ${#SYNCED_LIST[@]} -eq 0 ]; then
        echo "No synced cases to clean up."
        exit 0
    fi

    echo "${#SYNCED_LIST[@]} synced case(s) available for cleanup."
    echo ""

    CASES_TO_CLEAN=()
    for case_name in "${SYNCED_LIST[@]}"; do
        read -p "  Clean '${case_name}'? [y/N] " -n 1 -r
        echo ""
        if [[ $REPLY =~ ^[Yy]$ ]]; then
            CASES_TO_CLEAN+=("$case_name")
        fi
    done

    if [ ${#CASES_TO_CLEAN[@]} -eq 0 ]; then
        echo "Nothing to clean."
        exit 0
    fi

    echo ""
    echo "Will clean ${#CASES_TO_CLEAN[@]} case(s):"
    for case_name in "${CASES_TO_CLEAN[@]}"; do
        echo "  - $case_name"
    done
    if [ "$INCLUDE_CASES" = true ]; then
        echo "  (including case dirs and build artifacts)"
    fi
    echo ""
    read -p "Confirm? [y/N] " -n 1 -r
    echo ""

    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Aborted."
        exit 0
    fi

    for case_name in "${CASES_TO_CLEAN[@]}"; do
        echo "Cleaning '${case_name}'..."

        [ -d "${OUTPUT_DIR}/${case_name}" ] && rm -rf "${OUTPUT_DIR:?}/${case_name}" && echo "  Removed output"
        [ -d "${ARCHIVE_DIR}/${case_name}" ] && rm -rf "${ARCHIVE_DIR:?}/${case_name}" && echo "  Removed archive"

        if [ "$INCLUDE_CASES" = true ]; then
            [ -d "${BLD_DIR}/${case_name}" ] && rm -rf "${BLD_DIR:?}/${case_name}" && echo "  Removed build"
            [ -d "${CASES_DIR}/${case_name}" ] && rm -rf "${CASES_DIR:?}/${case_name}" && echo "  Removed case"
        fi
    done

    echo ""
    echo "Cleanup complete. ${#CASES_TO_CLEAN[@]} case(s) cleaned."
    exit 0
fi

# ---------------------------------------------------------------------------
# Batch mode: read CSV and invoke self for each row
# ---------------------------------------------------------------------------
if [ -n "${BATCH_FILE}" ]; then
    if [ ! -f "${BATCH_FILE}" ]; then
        echo "ERROR: Batch file not found: ${BATCH_FILE}"
        exit 1
    fi

    BATCH_EXIT=0
    LINE_NUM=0
    CASE_INDEX=0
    SHARED_TIMESTAMP=$(date -u +"%Y-%m-%dT%H-%M-%SZ")
    echo "Batch timestamp: ${SHARED_TIMESTAMP}"
    echo ""
    while IFS=, read -r csv_case csv_desc || [ -n "${csv_case}" ]; do
        LINE_NUM=$((LINE_NUM + 1))
        # Strip leading/trailing whitespace and quotes
        csv_case=$(echo "${csv_case}" | sed 's/^[[:space:]"]*//;s/[[:space:]"]*$//')
        csv_desc=$(echo "${csv_desc}" | sed 's/^[[:space:]"]*//;s/[[:space:]"]*$//')
        # Skip empty lines and comments
        [ -z "${csv_case}" ] && continue
        [[ "${csv_case}" == \#* ]] && continue
        # Skip header row if it looks like one
        [[ "${csv_case}" =~ ^[Cc]ase ]] && [ "${LINE_NUM}" -eq 1 ] && continue

        CASE_INDEX=$((CASE_INDEX + 1))
        PADDED_INDEX=$(printf "%03d" "${CASE_INDEX}")

        echo ""
        echo "================================================================"
        echo "  Batch ${PADDED_INDEX}: case=${csv_case}"
        echo "================================================================"

        EXTRA_ARGS=("--timestamp" "${SHARED_TIMESTAMP}" "--batch-index" "${PADDED_INDEX}")
        [ -n "${BUCKET_ARG}" ] && EXTRA_ARGS+=("-b" "${BUCKET_ARG}")
        [ "${DRY_RUN}" = true ] && EXTRA_ARGS+=("-n")

        if "$0" -c "${csv_case}" -d "${csv_desc}" "${EXTRA_ARGS[@]}" </dev/null; then
            echo "[BATCH] ${csv_case}: SUCCESS"
        else
            echo "[BATCH] ${csv_case}: FAILED"
            BATCH_EXIT=1
        fi
    done < "${BATCH_FILE}"

    echo ""
    echo "================================================================"
    echo "  Batch complete"
    echo "================================================================"
    exit ${BATCH_EXIT}
fi

# Auto-detect case name from current directory if not provided
if [ -z "${CASE_NAME}" ]; then
    if [ -f "./env_case.xml" ] && [ -f "./env_run.xml" ] && [ -f "./case.submit" ]; then
        CASE_NAME="$(basename "$(pwd)")"
        echo "Auto-detected case name: ${CASE_NAME}"
    else
        echo "ERROR: Case name not provided and current directory is not a CESM case directory."
        echo "Either run from a case directory or provide -c CASE_NAME"
        echo ""
        print_usage
        exit 1
    fi
fi

if [ -z "${DESCRIPTION}" ]; then
    echo "ERROR: Description is required (-d \"description\")"
    echo ""
    print_usage
    exit 1
fi

# Find case directory
CASE_DIR="${CESM_DATA_ROOT}/cases/${CASE_NAME}"
if [ ! -d "${CASE_DIR}" ]; then
    CASE_DIR="${CESM_HOME}/cases/${CASE_NAME}"
    if [ ! -d "${CASE_DIR}" ]; then
        echo "ERROR: Case directory not found: ${CASE_NAME}"
        echo "Looked in:"
        echo "  - ${CESM_DATA_ROOT}/cases/${CASE_NAME}"
        echo "  - ${CESM_HOME}/cases/${CASE_NAME}"
        exit 1
    fi
fi

# Find output directory
OUTPUT_DIR="${CESM_HOME}/output/${CASE_NAME}"

# Find archive directory
ARCHIVE_DIR="${CESM_HOME}/archive/${CASE_NAME}"
if [ ! -d "${ARCHIVE_DIR}" ]; then
    ARCHIVE_DIR="${CESM_DATA_ROOT}/archive/${CASE_NAME}"
fi

# Timing/logs directory
TIMING_DIR="${CASE_DIR}/timing"

# ---------------------------------------------------------------------------
# Generate run folder name
# Format (single): {TIMESTAMP}-{UUID}-cesm-{DESCRIPTION}
# Format (batch):  {TIMESTAMP}-{INDEX}-{UUID}-cesm-{DESCRIPTION}
# ---------------------------------------------------------------------------
RUN_TIMESTAMP="${BATCH_TIMESTAMP:-$(date -u +"%Y-%m-%dT%H-%M-%SZ")}"
RUN_PREFIX=$(cat /proc/sys/kernel/random/uuid | tr -d '-' | head -c 7)

# Create filename-safe description (truncated to 50 chars)
DESCRIPTION_FOR_SUFFIX=$(echo "$DESCRIPTION" | sed 's/[^a-zA-Z0-9 _-]//g' | sed 's/ /-/g')
DESCRIPTION_FOR_SUFFIX="${DESCRIPTION_FOR_SUFFIX:0:50}"
DESCRIPTION_FOR_SUFFIX=$(echo "$DESCRIPTION_FOR_SUFFIX" | sed 's/^-*//;s/-*$//')

if [ -n "${BATCH_INDEX}" ]; then
    RUN_FOLDER="${RUN_TIMESTAMP}-${BATCH_INDEX}-${RUN_PREFIX}-cesm-${DESCRIPTION_FOR_SUFFIX}"
else
    RUN_FOLDER="${RUN_TIMESTAMP}-${RUN_PREFIX}-cesm-${DESCRIPTION_FOR_SUFFIX}"
fi
RUN_DIR="runs/${RUN_FOLDER}"

# Never guess a bucket: refuse to proceed without an explicit destination so we
# can't silently write to another cluster's bucket. Resolved order is
# -b > CESM_OUTPUT_BUCKET (normally from /etc/profile.d/cesm-bucket.sh).
if [ -z "${BUCKET}" ]; then
    echo "ERROR: No output bucket configured for this cluster." >&2
    echo "  Expected CESM_OUTPUT_BUCKET to be set (normally by /etc/profile.d/cesm-bucket.sh)," >&2
    echo "  or pass an explicit bucket with -b gs://my-bucket (or s3://my-bucket)." >&2
    echo "  Note: 'sudo' and cron do not load the login environment, so CESM_OUTPUT_BUCKET" >&2
    echo "  may be unset there — pass -b explicitly in that case." >&2
    exit 1
fi

DEST="${BUCKET}/output/${RUN_DIR}"

# Create log directory
mkdir -p "${LOG_DIR}" 2>/dev/null || true
LOG_FILE="${LOG_DIR}/sync-output-${CASE_NAME}-$(date +%Y%m%d-%H%M%S).log"

# Logging
log_info() { echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] [INFO] $1" | tee -a "$LOG_FILE"; }
log_warn() { echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] [WARN] $1" | tee -a "$LOG_FILE"; }
log_error() { echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] [ERROR] $1" | tee -a "$LOG_FILE"; }

# ---------------------------------------------------------------------------
# Cloud-specific helper functions
# ---------------------------------------------------------------------------
cloud_upload_file() {
    local src="$1"
    local dest="$2"
    case "${CLOUD_PROVIDER}" in
        aws) aws s3 cp "$src" "$dest" 2>&1 | tee -a "${LOG_FILE}" ;;
        *)   gsutil cp "$src" "$dest" 2>&1 | tee -a "${LOG_FILE}" ;;
    esac
}

cloud_upload_stdin() {
    local dest="$1"
    case "${CLOUD_PROVIDER}" in
        aws) aws s3 cp - "$dest" ;;
        *)   gsutil cp - "$dest" ;;
    esac
}

echo "================================================"
echo "Syncing CESM Case Output"
echo "================================================"
echo ""
echo "Case:        ${CASE_NAME}"
echo "Case Dir:    ${CASE_DIR}"
echo "Output Dir:  ${OUTPUT_DIR}"
echo "Archive Dir: ${ARCHIVE_DIR}"
echo "Timing Dir:  ${TIMING_DIR}"
echo "Run Folder:  ${RUN_FOLDER}"
echo "Destination: ${DEST}/"
echo "Description: ${DESCRIPTION}"
echo ""

if [ "${DRY_RUN}" = true ]; then
    echo "[DRY RUN] Would upload the following:"
    echo "  - metadata.json -> ${DEST}/metadata.json"
    [ -d "${ARCHIVE_DIR}" ] && echo "  - ${ARCHIVE_DIR}/ -> ${DEST}/archive/"
    [ -d "${OUTPUT_DIR}" ] && echo "  - ${OUTPUT_DIR}/ -> ${DEST}/output/"
    echo "  - ${CASE_DIR}/ -> ${DEST}/case/"
    [ -d "${TIMING_DIR}" ] && echo "  - ${TIMING_DIR}/ -> ${DEST}/logs/"
    exit 0
fi

# Extract case metadata
COMPSET=$(grep -oP '(?<=--compset )[^\s]+' "${CASE_DIR}/README.case" 2>/dev/null || echo "unknown")
RESOLUTION=$(grep -oP '(?<=--res )[^\s]+' "${CASE_DIR}/README.case" 2>/dev/null || echo "unknown")
STOP_OPTION=$(grep -oP '(?<=<entry id="STOP_OPTION".*value=")[^"]+' "${CASE_DIR}/env_run.xml" 2>/dev/null || echo "")
STOP_N=$(grep -oP '(?<=<entry id="STOP_N".*value=")[^"]+' "${CASE_DIR}/env_run.xml" 2>/dev/null || echo "")

SCRIPT_START=$(date +%s)

# Upload metadata
log_info "Uploading metadata..."
METADATA_FILE="/tmp/run_metadata_$$.json"
cat > "${METADATA_FILE}" << EOF
{
    "run_id": "${RUN_PREFIX}",
    "run_folder": "${RUN_FOLDER}",
    "case_name": "${CASE_NAME}",
    "description": "${DESCRIPTION}",
    "timestamp": "${RUN_TIMESTAMP}",
    "cloud_provider": "${CLOUD_PROVIDER}",
    "compset": "${COMPSET}",
    "resolution": "${RESOLUTION}",
    "stop_option": "${STOP_OPTION}",
    "stop_n": "${STOP_N}",
    "hostname": "$(hostname)",
    "user": "$(whoami)"
}
EOF
cloud_upload_file "${METADATA_FILE}" "${DEST}/metadata.json"

# ---------------------------------------------------------------------------
# Sync directories: archive/, output/, case/, logs/
# ---------------------------------------------------------------------------
OVERALL_EXIT=0

# Convert glob exclude patterns to gsutil regex
# e.g. "*.o" -> ".*\.o$", "bld/*" -> "bld/.*"
globs_to_regex() {
    local patterns=("$@")
    local regex_parts=()
    for pattern in "${patterns[@]}"; do
        # Escape dots, convert * to .*, anchor end with $
        local re
        re=$(echo "$pattern" | sed 's/\./\\./g' | sed 's/\*/.*/g')
        regex_parts+=("${re}$")
    done
    # Join with |
    local IFS='|'
    echo "${regex_parts[*]}"
}

sync_dir() {
    local src="$1"
    local target_name="$2"
    shift 2
    local excludes=("$@")

    if [ -d "${src}" ]; then
        log_info "Syncing ${target_name}/..."
        local exit_code=0
        case "${CLOUD_PROVIDER}" in
            aws)
                local -a sync_args=(--delete)
                for pattern in "${excludes[@]}"; do
                    sync_args+=(--exclude "$pattern")
                done
                if aws s3 sync "${src}/" "${DEST}/${target_name}/" "${sync_args[@]}" 2>&1 | tee -a "${LOG_FILE}"; then
                    exit_code=0
                else
                    exit_code=1
                fi
                ;;
            *)
                local -a rsync_args=(-m rsync -r)
                if [ ${#excludes[@]} -gt 0 ]; then
                    local regex
                    regex=$(globs_to_regex "${excludes[@]}")
                    rsync_args+=(-x "${regex}")
                fi
                if gsutil "${rsync_args[@]}" "${src}/" "${DEST}/${target_name}/" 2>&1 | tee -a "${LOG_FILE}"; then
                    exit_code=0
                else
                    exit_code=1
                fi
                ;;
        esac
        if [ ${exit_code} -eq 0 ]; then
            log_info "${target_name}/ sync complete"
        else
            log_error "${target_name}/ sync failed"
            OVERALL_EXIT=1
        fi
    else
        log_warn "${target_name}/ skipped (not found: ${src})"
    fi
}

sync_dir "${ARCHIVE_DIR}" "archive"
sync_dir "${OUTPUT_DIR}" "output"
sync_dir "${CASE_DIR}" "case" '*.o' '*.exe' 'bld/*' '.cesm-mods/.git/*'
sync_dir "${TIMING_DIR}" "logs"

# ---------------------------------------------------------------------------
# Description file and execution log at runs/ level
# ---------------------------------------------------------------------------
SCRIPT_DURATION=$(( $(date +%s) - SCRIPT_START ))

echo "${DESCRIPTION}" | cloud_upload_stdin "${BUCKET}/output/runs/${RUN_FOLDER}.description.txt" 2>/dev/null || true

cat << EOF | cloud_upload_stdin "${BUCKET}/output/runs/${RUN_FOLDER}.cesm.log" 2>/dev/null || true
CESM Data Sync Log
========================
Run Folder: ${RUN_FOLDER}
Case: ${CASE_NAME}
Description: ${DESCRIPTION}
Hostname: $(hostname)
Duration: ${SCRIPT_DURATION}s
Status: $([ ${OVERALL_EXIT} -eq 0 ] && echo "SUCCESS" || echo "FAILED")
Destination: ${DEST}
========================
EOF

rm -f "${METADATA_FILE}"

# Write local sync metadata for --verify and --cleanup
LOCAL_SYNC="${CASE_DIR}/${SYNC_META_FILE}"
if [ ${OVERALL_EXIT} -eq 0 ]; then
    python3 -c "
import json, os
path = '${LOCAL_SYNC}'
data = {'syncs': []}
if os.path.exists(path):
    with open(path) as f:
        data = json.load(f)
data['syncs'].append({
    'run_folder': '${RUN_FOLDER}',
    'dest': '${DEST}',
    'bucket': '${BUCKET}',
    'timestamp': '$(date -u +%Y-%m-%dT%H:%M:%SZ)',
    'description': '${DESCRIPTION}'
})
with open(path, 'w') as f:
    json.dump(data, f, indent=2)
" 2>/dev/null || true
fi

echo ""
echo "================================================"
echo "Upload Complete"
echo "================================================"
echo ""
echo "Run Folder:  ${RUN_FOLDER}"
echo "Data uploaded to: ${DEST}/"
echo ""
case "${CLOUD_PROVIDER}" in
    aws)
        echo "To list:     aws s3 ls ${DEST}/"
        echo "To download: aws s3 sync ${DEST}/ ./"
        ;;
    *)
        echo "To list:     gsutil ls ${DEST}/"
        echo "To download: gsutil -m cp -r ${DEST}/ ./"
        ;;
esac

# Cache the run's input data back to the bucket so future clusters / reruns pull
# it from cloud storage instead of re-downloading from NCAR. Incremental and
# best-effort — never affects the output-sync result. sync-input owns the actual
# push (its --upload mode); we just trigger it here, post-run, where the input is
# fully present and we don't interfere with the build/submit flow.
if [ "${CACHE_INPUT}" = true ] && [ "${DRY_RUN}" = false ] \
    && command -v sync-input >/dev/null 2>&1 \
    && [ -d "${CESM_DATA_ROOT}/inputdata" ]; then
    echo ""
    echo "Caching input data to the bucket for reuse (incremental)..."
    sync-input --upload || echo "WARNING: input cache upload failed (non-fatal)"
fi

exit ${OVERALL_EXIT}
