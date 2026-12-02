#!/bin/bash
# =============================================================================
# CESM Sync Log Viewer
# =============================================================================
# View logs from sync-input and sync-cesm-data operations.
# Logs are stored in /shared/cesm/logs/ by the sync scripts.
#
# Usage: view-sync-logs [OPTIONS]
# =============================================================================

LOG_DIR="${CESM_DATA_ROOT:-/shared/cesm}/logs"

show_help() {
    cat << 'HELP'
CESM Sync Log Viewer
Usage: view-sync-logs [OPTIONS]

OPTIONS:
    -f, --follow        Follow the latest log file in real-time (like tail -f)
    -e, --errors        Show only ERROR and WARN messages
    -l, --latest        Show only the most recent log file
    -s, --stats         Show sync statistics summary
    -h, --help          Show this help message

EXAMPLES:
    view-sync-logs                  # List all log files
    view-sync-logs -l               # Show latest log file
    view-sync-logs -f               # Follow latest log in real-time
    view-sync-logs -e               # Show only errors and warnings
    view-sync-logs -s               # Show sync statistics

HELP
    echo "LOG DIRECTORY: ${LOG_DIR}"
}

show_stats() {
    echo "CESM Sync Statistics Summary"
    echo "============================"
    echo ""
    echo "Log directory: ${LOG_DIR}"

    if [[ ! -d "${LOG_DIR}" ]]; then
        echo "No log directory found at ${LOG_DIR}"
        return 1
    fi

    local input_logs output_logs total_size
    input_logs=$(find "${LOG_DIR}" -name 'sync-input-*.log' 2>/dev/null | wc -l)
    output_logs=$(find "${LOG_DIR}" -name 'sync-output-*.log' 2>/dev/null | wc -l)
    total_size=$(du -sh "${LOG_DIR}" 2>/dev/null | cut -f1 || echo 'unknown')

    echo "Total size: ${total_size}"
    echo ""
    echo "Log Files:"
    echo "  Input sync logs:  ${input_logs}"
    echo "  Output sync logs: ${output_logs}"
    echo ""

    # Show latest of each type
    local latest_input latest_output
    latest_input=$(find "${LOG_DIR}" -name 'sync-input-*.log' -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)
    latest_output=$(find "${LOG_DIR}" -name 'sync-output-*.log' -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)

    if [[ -n "${latest_input}" ]]; then
        echo "Latest input sync:  $(basename "${latest_input}")"
    fi
    if [[ -n "${latest_output}" ]]; then
        echo "Latest output sync: $(basename "${latest_output}")"
    fi
}

get_latest_log() {
    find "${LOG_DIR}" -name '*.log' -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-
}

# Parse arguments
FOLLOW=false
ERRORS_ONLY=false
LATEST_ONLY=false
STATS=false

while [[ $# -gt 0 ]]; do
    case $1 in
        -f|--follow)
            FOLLOW=true
            shift
            ;;
        -e|--errors)
            ERRORS_ONLY=true
            shift
            ;;
        -l|--latest)
            LATEST_ONLY=true
            shift
            ;;
        -s|--stats)
            STATS=true
            shift
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            echo "Use -h or --help for usage information"
            exit 1
            ;;
    esac
done

# Check log directory exists
if [[ ! -d "${LOG_DIR}" ]]; then
    echo "No log directory found at ${LOG_DIR}"
    echo "This may indicate that no sync operations have been performed yet."
    exit 1
fi

# Handle stats
if $STATS; then
    show_stats
    exit 0
fi

# Handle follow mode
if $FOLLOW; then
    LATEST=$(get_latest_log)
    if [[ -z "${LATEST}" ]]; then
        echo "No log files found in ${LOG_DIR}"
        exit 1
    fi
    echo "Following ${LATEST} (Ctrl+C to exit)..."
    echo "========================================================"
    if $ERRORS_ONLY; then
        tail -f "${LATEST}" | grep -E -i 'error|warn|fail'
    else
        tail -f "${LATEST}"
    fi
    exit 0
fi

# Handle latest mode
if $LATEST_ONLY; then
    LATEST=$(get_latest_log)
    if [[ -z "${LATEST}" ]]; then
        echo "No log files found in ${LOG_DIR}"
        exit 1
    fi
    echo "=== $(basename "${LATEST}") ==="
    if $ERRORS_ONLY; then
        grep -E -i 'error|warn|fail' "${LATEST}" || echo "No errors or warnings found."
    else
        cat "${LATEST}"
    fi
    exit 0
fi

# Handle errors-only across all logs
if $ERRORS_ONLY; then
    echo "Errors and warnings from all log files:"
    echo "========================================"
    for logfile in $(find "${LOG_DIR}" -name '*.log' -printf '%T@ %p\n' 2>/dev/null | sort -rn | cut -d' ' -f2-); do
        matches=$(grep -E -i 'error|warn|fail' "${logfile}" 2>/dev/null)
        if [[ -n "${matches}" ]]; then
            echo ""
            echo "=== $(basename "${logfile}") ==="
            echo "${matches}"
        fi
    done
    exit 0
fi

# Default: list all log files
echo "CESM Sync Log Files"
echo "==================="
echo "Directory: ${LOG_DIR}"
echo ""

ls -lhtr "${LOG_DIR}"/*.log 2>/dev/null || echo "No log files found."
echo ""
echo "Use 'view-sync-logs -l' to view the latest log"
echo "Use 'view-sync-logs -f' to follow the latest log in real-time"
