#!/bin/bash
# =============================================================================
# Slurm workload-cost adapter — per-job emitter (EpilogSlurmctld)
# =============================================================================
# Runs once on the controller when a job completes. Reads the job's allocation
# from sacct, computes node-seconds, maps the partition to an instance type, and
# writes ONE JSON record per job to the native cost store:
#
#   GCP: BigQuery streaming insert   (bq insert  → $COST_BQ_TABLE)
#   AWS: an S3 object                (aws s3 cp  → $COST_S3_URI/dt=<date>/…)
#
# Cost is applied later by the v_job_costs view (joining instance_prices) — this
# script never prices, never blocks, and never fails a job (always exits 0).
#
# Install: copy to /usr/local/sbin/cost_epilog.sh on the controller and set
#   EpilogSlurmctld=/usr/local/sbin/cost_epilog.sh in slurm.conf, then reconfigure.
#
# Config via env (set on the controller, e.g. /etc/default/cost-epilog):
#   COST_CLOUD=aws|gcp                 COST_CLUSTER=<name>
#   GCP: COST_BQ_TABLE=project:dataset.job_costs
#   AWS: COST_S3_URI=s3://bucket/per-job          (uses the instance role)
#   COST_PARTITION_INSTANCE="h4d=h4d-standard-192,c2d=c2d-highcpu-112,…"
#       fleet-specific partition→instance map (falls back to a built-in default)
# =============================================================================
set -uo pipefail

# --- pure helpers (sourced by tests) ----------------------------------------

# Elapsed ([DD-]HH:MM:SS) -> seconds.
elapsed_to_seconds() {
    local e="${1:-0}" days=0 hh mm ss rest
    case "${e}" in
        *-*)
            days="${e%%-*}"
            rest="${e#*-}"
            ;;
        *) rest="${e}" ;;
    esac
    IFS=':' read -r hh mm ss <<EOF
${rest}
EOF
    : "${hh:=0}" "${mm:=0}" "${ss:=0}"
    echo $(((10#${days} * 86400) + (10#${hh:-0} * 3600) + (10#${mm:-0} * 60) + 10#${ss:-0}))
}

# Partition -> instance type. Fleet map from $COST_PARTITION_INSTANCE, else default.
instance_for_partition() {
    local part="$1" map="${COST_PARTITION_INSTANCE:-}" kv
    if [ -n "${map}" ]; then
        local IFS=','
        for kv in ${map}; do
            [ "${kv%%=*}" = "${part}" ] && {
                echo "${kv#*=}"
                return
            }
        done
    fi
    case "${part}" in
        h4d) echo "h4d-standard-192" ;;
        h3) echo "h3-standard-88" ;;
        c2d) echo "c2d-highcpu-112" ;;
        production | queue1 | compute) echo "hpc7a.96xlarge" ;;
        hpc7a-48xl) echo "hpc7a.48xlarge" ;;
        hpc6a-48xl) echo "hpc6a.48xlarge" ;;
        *) echo "unknown" ;;
    esac
}

# Build the per-job JSON line from positional fields.
build_job_json() {
    # job_id cluster cloud partition instance_type user job_name state start end
    #   elapsed_s alloc_nodes alloc_cpus node_seconds inserted_at
    printf '{"job_id":"%s","cluster":"%s","cloud":"%s","partition":"%s","instance_type":"%s","user":"%s","job_name":"%s","state":"%s","start":"%s","end":"%s","elapsed_s":%s,"alloc_nodes":%s,"alloc_cpus":%s,"node_seconds":%s,"inserted_at":"%s"}' \
        "$1" "$2" "$3" "$4" "$5" "$6" "$7" "$8" "$9" "${10}" "${11}" "${12}" "${13}" "${14}" "${15}"
}

# Write one JSON record to the cloud-native sink (best-effort, never fails).
write_record() {
    local json="$1" job_id="$2" dt
    case "${COST_CLOUD:-}" in
        gcp)
            [ -n "${COST_BQ_TABLE:-}" ] || return 0
            printf '%s\n' "${json}" | bq insert --ignore_unknown_values "${COST_BQ_TABLE}" >/dev/null 2>&1 || true
            ;;
        aws)
            [ -n "${COST_S3_URI:-}" ] || return 0
            dt="$(date -u +%F)"
            printf '%s\n' "${json}" |
                aws s3 cp - "${COST_S3_URI%/}/dt=${dt}/${job_id}-$(date -u +%s%N).json" >/dev/null 2>&1 || true
            ;;
        *) return 0 ;;
    esac
}

# --- main -------------------------------------------------------------------

main() {
    [ -n "${SLURM_JOB_ID:-}" ] || return 0

    # EpilogSlurmctld runs with a minimal environment — load config (COST_CLOUD,
    # COST_CLUSTER, COST_BQ_TABLE / COST_S3_URI, COST_PARTITION_INSTANCE) from here.
    # shellcheck disable=SC1091
    [ -r /etc/default/cost-epilog ] && . /etc/default/cost-epilog

    local cluster cloud row
    cluster="${COST_CLUSTER:-$(hostname -s | sed 's/-controller$//')}"
    cloud="${COST_CLOUD:-unknown}"

    # Allocation row only (-X drops .batch/.extern steps).
    row="$(sacct -j "${SLURM_JOB_ID}" -X -P --noheader \
        --format=JobID,JobName,Partition,AllocNodes,AllocCPUS,Elapsed,State,Start,End,User \
        2>/dev/null | head -n1 || true)"
    [ -n "${row}" ] || return 0

    local job_id job_name partition alloc_nodes alloc_cpus elapsed state start end user
    IFS='|' read -r job_id job_name partition alloc_nodes alloc_cpus elapsed state start end user <<EOF
${row}
EOF

    local elapsed_s node_seconds instance_type json
    elapsed_s="$(elapsed_to_seconds "${elapsed:-0}")"
    : "${alloc_nodes:=0}" "${alloc_cpus:=0}"
    node_seconds=$((10#${alloc_nodes:-0} * elapsed_s))
    instance_type="$(instance_for_partition "${partition:-}")"

    json="$(build_job_json "${job_id}" "${cluster}" "${cloud}" "${partition}" "${instance_type}" \
        "${user}" "${job_name}" "${state}" "${start}" "${end}" \
        "${elapsed_s}" "${alloc_nodes}" "${alloc_cpus}" "${node_seconds}" "$(date -u +%FT%TZ)")"

    write_record "${json}" "${job_id}"
}

# Run only when executed, not when sourced (tests source the helpers above).
if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then
    main
    exit 0
fi
