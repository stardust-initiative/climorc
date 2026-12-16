#!/bin/bash
# =============================================================================
# Parse Darshan I/O Profiling Logs for OTel Collection
# =============================================================================
# Darshan produces binary .darshan files. This script parses them into
# structured text that the OpenTelemetry collector ships to the cloud (darshan_io).
#
# Runs every minute via cron on the head node.
# Idempotent — skips files already parsed (tracked via .parsed marker).
#
# Requires: darshan-parser (installed by install_observability.sh)
# =============================================================================

DARSHAN_LOG_PATH="${DARSHAN_LOG_PATH:-/shared/cesm/logs/darshan}"
PARSED_DIR="${PARSED_DIR:-/shared/cesm/logs/darshan-parsed}"

# Exit silently if darshan-parser not installed (no observability build).
command -v darshan-parser &>/dev/null || exit 0

# The darshan runtime is built with a fixed --with-log-path and writes logs to
# date-based subdirs (<path>/YYYY/M/D/) that it does NOT create itself — so if
# the dir for the run's day is missing, the run produces no .darshan file at all
# (this is why darshan_io had no data on freshly-built clusters). This cron runs
# every minute, so create today's and tomorrow's dirs to keep the structure
# current across the midnight boundary. They must be world-writable: compute
# ranks (running as the submitting user) write the logs.
for _d in "$(date +%Y/%-m/%-d)" "$(date -d tomorrow +%Y/%-m/%-d)"; do
    mkdir -p "$DARSHAN_LOG_PATH/$_d" 2>/dev/null && chmod 1777 "$DARSHAN_LOG_PATH/$_d" 2>/dev/null
done

mkdir -p "$PARSED_DIR"

# Darshan writes to date-based subdirs (YYYY/M/D/) under the log path
for darshan_file in "$DARSHAN_LOG_PATH"/*.darshan "$DARSHAN_LOG_PATH"/*/*.darshan "$DARSHAN_LOG_PATH"/*/*/*.darshan "$DARSHAN_LOG_PATH"/*/*/*/*.darshan; do
    [ -f "$darshan_file" ] || continue

    base=$(basename "$darshan_file" .darshan)
    parsed="$PARSED_DIR/${base}.log"
    marker="$PARSED_DIR/${base}.parsed"

    # Skip if already parsed
    [ -f "$marker" ] && continue

    # Parse the binary log (--total for aggregate counters across all files)
    raw=$(darshan-parser --total "$darshan_file" 2>/dev/null) || continue

    # Extract job metadata
    job_id=$(echo "$raw" | grep "^# jobid:" | awk '{print $3}')
    exe=$(echo "$raw" | grep "^# exe:" | sed 's/^# exe: //')
    start_time=$(echo "$raw" | grep "^# start_time:" | awk '{print $3}')
    end_time=$(echo "$raw" | grep "^# end_time:" | awk '{print $3}')
    run_time=$(echo "$raw" | grep "^# run time:" | awk '{print $4}')
    nprocs=$(echo "$raw" | grep "^# nprocs:" | awk '{print $3}')

    # Extract POSIX I/O totals
    posix_reads=$(echo "$raw" | grep "total_POSIX_READS:" | awk '{print $2}' | head -1)
    posix_writes=$(echo "$raw" | grep "total_POSIX_WRITES:" | awk '{print $2}' | head -1)
    posix_bytes_read=$(echo "$raw" | grep "total_POSIX_BYTES_READ:" | awk '{print $2}' | head -1)
    posix_bytes_written=$(echo "$raw" | grep "total_POSIX_BYTES_WRITTEN:" | awk '{print $2}' | head -1)
    posix_read_time=$(echo "$raw" | grep "total_POSIX_F_READ_TIME:" | awk '{print $2}' | head -1)
    posix_write_time=$(echo "$raw" | grep "total_POSIX_F_WRITE_TIME:" | awk '{print $2}' | head -1)
    posix_meta_time=$(echo "$raw" | grep "total_POSIX_F_META_TIME:" | awk '{print $2}' | head -1)

    # Extract MPI-IO totals (present when using PnetCDF/parallel I/O)
    mpiio_reads=$(echo "$raw" | grep "total_MPIIO_INDEP_READS:" | awk '{print $2}' | head -1)
    mpiio_writes=$(echo "$raw" | grep "total_MPIIO_INDEP_WRITES:" | awk '{print $2}' | head -1)
    mpiio_bytes_read=$(echo "$raw" | grep "total_MPIIO_BYTES_READ:" | awk '{print $2}' | head -1)
    mpiio_bytes_written=$(echo "$raw" | grep "total_MPIIO_BYTES_WRITTEN:" | awk '{print $2}' | head -1)

    # Write structured output for OTel filelog
    # Format: key=value pairs on each line, one record per file
    cat > "$parsed" <<EOF
job_id=${job_id:-unknown} exe=${exe:-unknown} nprocs=${nprocs:-0} run_time=${run_time:-0} start_time=${start_time:-0} end_time=${end_time:-0}
posix_reads=${posix_reads:-0} posix_writes=${posix_writes:-0} posix_bytes_read=${posix_bytes_read:-0} posix_bytes_written=${posix_bytes_written:-0} posix_read_time=${posix_read_time:-0} posix_write_time=${posix_write_time:-0} posix_meta_time=${posix_meta_time:-0}
mpiio_reads=${mpiio_reads:-0} mpiio_writes=${mpiio_writes:-0} mpiio_bytes_read=${mpiio_bytes_read:-0} mpiio_bytes_written=${mpiio_bytes_written:-0}
EOF

    touch "$marker"
done
