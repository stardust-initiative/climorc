#!/bin/bash
# =============================================================================
# Decompress CESM Build/Run Logs for OTel Collection
# =============================================================================
# CESM gzips build logs after completion and st_archive moves+gzips run logs.
# This script decompresses them to a staging directory where OTel filelog
# can read them.
#
# Runs every minute via cron on the head node.
# Idempotent — skips files already decompressed.
# =============================================================================

STAGING="/shared/cesm/logs/detailed"
mkdir -p "$STAGING/builds" "$STAGING/runs"

# Decompress build logs (bld_cases/CASE/*.bldlog.*.gz)
for gz in /shared/cesm/CESM2.1.5/bld_cases/*/*.bldlog.*.gz; do
    [ -f "$gz" ] || continue
    out="$STAGING/builds/$(basename "$gz" .gz)"
    [ -f "$out" ] && continue
    zcat "$gz" > "$out" 2>/dev/null
done

# Decompress run/archive logs (archive/CASE/logs/*.log.*.gz)
for gz in /shared/cesm/CESM2.1.5/archive/*/logs/*.log.*.gz; do
    [ -f "$gz" ] || continue
    case_name=$(echo "$gz" | sed 's|.*/archive/\([^/]*\)/logs/.*|\1|')
    mkdir -p "$STAGING/runs/$case_name"
    out="$STAGING/runs/$case_name/$(basename "$gz" .gz)"
    [ -f "$out" ] && continue
    zcat "$gz" > "$out" 2>/dev/null
done
