# Observability Guide

How to use the observability stack to diagnose cluster issues, debug job failures, and optimize CESM performance. Works identically on AWS and GCP.

## Stack

All clusters ship metrics and logs to a single ClickHouse Cloud instance via OpenTelemetry Collector.

**Access points:**
- **Grafana Cloud** — your `https://<org>.grafana.net` (dashboards with cluster selector)
- **ClickHouse SQL console** — https://clickhouse.cloud (ad-hoc queries)

**Every metric and log entry carries:**
- `cluster` — deployment name (e.g., `cesm-usc1b`, `cesm-eun1b-dev`)
- `cloud` — `aws` or `gcp`
- `role` — `head-node` or `compute`

**Dashboards:**
| Dashboard | URL | Use Case |
|---|---|---|
| CESM Cluster Overview | `/d/cesm-cluster-overview-v2` | Cluster health at a glance |
| Job & Case Troubleshooting | `/d/cesm-job-troubleshooting` | Debug job failures |
| CESM Performance | `/d/cesm-performance` | Analyze performance issues |

**ClickHouse tables:**
| Table | Contains |
|---|---|
| `otel_metrics_gauge` | Point-in-time values: Slurm state, CPU load, memory |
| `otel_metrics_sum` | Cumulative counters: CPU time, disk I/O, network bytes |
| `otel_logs` | All logs: syslog, Slurm, CESM, CaseStatus, GPTL timing, Darshan I/O |

**Log sources** (`LogAttributes['job']`):
| Source | Content | Cloud |
|---|---|---|
| `syslog` | OS events, OOM kills, hardware errors | Both (head + compute) |
| `slurm` | Slurm controller/daemon logs | Both (head only) |
| `cesm` | CESM init and sync logs | Both (head only) |
| `cesm_casestatus` | Structured case lifecycle events (build, run, archive) | Both |
| `cesm_build` | CESM build logs (decompressed from gzipped archives) | Both |
| `cesm_run` | CESM run logs (decompressed from gzipped archives) | Both |
| `cesm_timing` | GPTL timing (component walltimes, throughput) | Both |
| `darshan_io` | Darshan I/O profiling (POSIX + MPI-IO stats) | Both |

Replace `CLUSTER` with your cluster name in all queries below. Use the Grafana `cluster` dropdown to avoid typing it.

---

## 1. Cluster Status

**Dashboard:** CESM Cluster Overview

Open the dashboard and select your cluster. The top row gives you an instant snapshot.

### Is the cluster healthy?

**Dashboard panels:** Jobs Running, Jobs Pending, CPUs Allocated/Total/Idle, CPU Load

```sql
SELECT MetricName, argMax(Value, TimeUnix) as current_value
FROM otel_metrics_gauge
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND MetricName IN ('slurm_cpus_total', 'slurm_cpus_idle', 'slurm_cpu_load',
                     'slurm_mem_alloc', 'slurm_mem_free')
GROUP BY MetricName;
```

### Are nodes stuck or down?

**Dashboard panel:** Nodes by State

```sql
SELECT Attributes['state'] as state, argMax(Value, TimeUnix) as node_count
FROM otel_metrics_gauge
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND MetricName = 'slurm_node_count_per_state'
GROUP BY state;
```

Healthy: `idle~` (powered down, auto-scaling normal), `mix`, `idle`. Problem: `down`, `drain`, `error`.

### Which partition is being used?

**Dashboard panel:** Partition CPU Allocation

```sql
SELECT Attributes['partition'] as partition, argMax(Value, TimeUnix) as allocated_cpus
FROM otel_metrics_gauge
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND MetricName = 'slurm_partition_alloc_cpus'
GROUP BY partition ORDER BY allocated_cpus DESC;
```

If jobs are on a fallback partition (e.g., c2d instead of h4d), the primary partition may be stocked out.

### Are jobs waiting too long?

**Dashboard panel:** Jobs Running / Pending (timeseries)

```sql
SELECT toStartOfInterval(TimeUnix, INTERVAL 5 minute) as time,
    avgIf(Value, Attributes['state'] = 'PENDING') as pending,
    avgIf(Value, Attributes['state'] = 'RUNNING') as running
FROM otel_metrics_gauge
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND MetricName = 'slurm_account_job_state_total'
  AND TimeUnix > now() - INTERVAL 24 HOUR
GROUP BY time ORDER BY time;
```

Persistent pending (>10 min) with 0 running = nodes can't start (stockout, quota, config error).

### Why are jobs pending?

**Dashboard panel:** Pending Reasons

```sql
SELECT Attributes['reason'] as reason, argMax(Value, TimeUnix) as count
FROM otel_metrics_gauge
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND MetricName = 'slurm_pending_reason_total'
GROUP BY reason HAVING count > 0 ORDER BY count DESC;
```

Common reasons:
- `Resources` — waiting for nodes to scale up (normal, 2-5 min)
- `Priority` — lower-priority job waiting
- `Dependency` — job depends on another (e.g., `st_archive` waits for `case.run`)
- `QOSMaxJobsPerUserLimit` — user quota hit

### CPU and memory utilization

**Dashboard panels:** CPU Allocation, Memory (timeseries)

```sql
-- CPU utilization over time
SELECT toStartOfInterval(TimeUnix, INTERVAL 5 minute) as time,
    avgIf(Value, MetricName = 'slurm_cpus_total') as total,
    avgIf(Value, MetricName = 'slurm_cpus_idle') as idle,
    round((1 - avgIf(Value, MetricName = 'slurm_cpus_idle') /
               avgIf(Value, MetricName = 'slurm_cpus_total')) * 100, 1) as utilization_pct
FROM otel_metrics_gauge
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND MetricName IN ('slurm_cpus_total', 'slurm_cpus_idle')
  AND TimeUnix > now() - INTERVAL 24 HOUR
GROUP BY time ORDER BY time;
```

Low utilization + running jobs = NTASKS too low for the node type. Use `climorc gcp cesm suggest-tasks` or `climorc aws cesm suggest-tasks` to get the right value.

### Are compute nodes reporting?

```sql
SELECT ResourceAttributes['cluster'] as cluster, ResourceAttributes['role'] as role,
    count() as metric_count
FROM otel_metrics_gauge
WHERE TimeUnix > now() - INTERVAL 10 MINUTE
GROUP BY cluster, role ORDER BY cluster, role;
```

If only `head-node` appears during a running job, compute node OTel isn't working.

### Cross-cloud comparison

```sql
SELECT ResourceAttributes['cluster'] as cluster, round(avg(Value), 2) as avg_load_1m
FROM otel_metrics_gauge
WHERE MetricName = 'system.cpu.load_average.1m'
  AND TimeUnix > now() - INTERVAL 1 HOUR
GROUP BY cluster;
```

---

## 2. Job Failures

**Dashboard:** Job & Case Troubleshooting

Select your cluster and case name. The dashboard shows the full case lifecycle.

### Did the case succeed or fail?

**Dashboard panels:** CaseStatus Timeline, Successes, Errors

```sql
SELECT Timestamp, LogAttributes['event'] as event, LogAttributes['status'] as status,
    LogAttributes['details'] as details
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['job'] = 'cesm_casestatus'
ORDER BY Timestamp DESC LIMIT 20;
```

Look for:
- `case.build success` / `case.run success` — completed normally
- `case.build error` / `case.run error` — failed (dig into build or run logs)
- `model execution success` — the MPI process completed
- `st_archive success` — output archived

### Which cases failed recently?

```sql
SELECT LogAttributes['event'] as event, LogAttributes['status'] as status,
    count() as occurrences, max(Timestamp) as last_seen
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['job'] = 'cesm_casestatus'
  AND LogAttributes['status'] = 'error'
GROUP BY event, status ORDER BY last_seen DESC;
```

### Why did the build fail?

Build logs are decompressed by a cron job every minute:

```sql
SELECT Timestamp, Body
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['job'] = 'cesm_build'
ORDER BY Timestamp DESC LIMIT 100;
```

Common build failures:
- Fortran compilation errors — check mods for syntax issues
- Missing libraries — `set_case_env.sh` not sourced, or MPI path wrong
- `case.setup` not run — forgot to run setup before build

### Why did the run crash?

Run logs are decompressed by a cron job every minute:

```sql
SELECT Timestamp, Body
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['job'] = 'cesm_run'
  AND Body LIKE '%CASE_NAME%'
ORDER BY Timestamp DESC LIMIT 100;
```

Common run failures:
- `SIGTERM` / `SIGKILL` — OOM or walltime exceeded
- `MPI_ABORT` — MPI process crashed (check atm.log, cesm.log)
- Numerical instability — NaN in output, timestep too large

### Syslog errors around the failure

**Dashboard panel:** Syslog — ERROR / WARNING / OOM / kill

```sql
SELECT Timestamp, Body
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['job'] = 'syslog'
  AND (Body LIKE '%ERROR%' OR Body LIKE '%OOM%' OR Body LIKE '%kill%')
  AND Timestamp BETWEEN '<start>' AND '<end>'
ORDER BY Timestamp DESC LIMIT 50;
```

### All logs around a time window

**Dashboard panel:** Combined Log Viewer

```sql
SELECT Timestamp, LogAttributes['job'] as source, Body
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND Timestamp BETWEEN '<start>' AND '<end>'
ORDER BY Timestamp DESC LIMIT 200;
```

Filter by source: `slurm`, `syslog`, `cesm`, `cesm_casestatus`, `cesm_build`, `cesm_run`.

### Did the data sync succeed?

```sql
SELECT Timestamp, Body
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['job'] = 'cesm'
  AND Body LIKE '%sync%'
ORDER BY Timestamp DESC LIMIT 20;
```

---

## 3. Performance Issues

**Dashboard:** CESM Performance

Select your cluster and case name.

### Which component is the bottleneck? (GPTL Timing)

CESM runs ATM, OCN, LND, ICE, CPL, ROF, GLC as coupled components. If one is much slower, it's the bottleneck.

**Dashboard panels:** Component Breakdown (pie), Component Details (table)

```sql
SELECT LogAttributes['component'] as component,
    toFloat64OrZero(LogAttributes['walltime']) as walltime_sec,
    toFloat64OrZero(LogAttributes['myears_wday']) as throughput
FROM otel_logs
WHERE LogAttributes['job'] = 'cesm_timing'
  AND ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['case_name'] = 'CASE_NAME'
ORDER BY walltime_sec DESC;
```

**What to look for:**
- **ATM dominates** (>90%) — normal for atmosphere-heavy compsets (F2000climo, B1850)
- **CPL is high** relative to ATM — coupler bottleneck, usually load imbalance
- **LND or ICE unexpectedly high** — check mods for those components
- **All components similar** — well balanced, total throughput is limited by coupling overhead

### Component breakdown as percentages

```sql
WITH total AS (
    SELECT toFloat64OrZero(LogAttributes['walltime']) as tot
    FROM otel_logs
    WHERE LogAttributes['job'] = 'cesm_timing'
      AND LogAttributes['case_name'] = 'CASE_NAME'
      AND LogAttributes['component'] = 'TOT'
      AND ResourceAttributes['cluster'] = 'CLUSTER'
    LIMIT 1
)
SELECT LogAttributes['component'] as component,
    toFloat64OrZero(LogAttributes['walltime']) as walltime_sec,
    round(toFloat64OrZero(LogAttributes['walltime']) * 100.0 / total.tot, 1) as pct
FROM otel_logs, total
WHERE LogAttributes['job'] = 'cesm_timing'
  AND LogAttributes['case_name'] = 'CASE_NAME'
  AND LogAttributes['component'] NOT IN ('TOT', 'WAV', 'ESP')
  AND ResourceAttributes['cluster'] = 'CLUSTER'
  AND toFloat64OrZero(LogAttributes['walltime']) > 0
ORDER BY walltime_sec DESC;
```

### Compare throughput across cases

**Dashboard panels:** Throughput — All Cases, Throughput bar chart

```sql
SELECT LogAttributes['case_name'] as case_name,
    toFloat64OrZero(LogAttributes['walltime']) / 3600 as walltime_hours,
    toFloat64OrZero(LogAttributes['myears_wday']) as model_years_per_wallday
FROM otel_logs
WHERE LogAttributes['job'] = 'cesm_timing'
  AND LogAttributes['component'] = 'TOT'
  AND ResourceAttributes['cluster'] = 'CLUSTER'
ORDER BY model_years_per_wallday DESC;
```

Higher `model_years_per_wallday` = better. Compare across:
- Different resolutions (f19 vs f09)
- Different compsets (F2000climo vs B1850)
- Different node counts (NTASKS)
- With/without mods applied
- Different clouds/regions

### Compare throughput across clusters

**Dashboard panels:** Throughput by Cluster, Load Average by Cluster

```sql
SELECT ResourceAttributes['cluster'] as cluster, ResourceAttributes['cloud'] as cloud,
    LogAttributes['case_name'] as case_name,
    toFloat64OrZero(LogAttributes['myears_wday']) as throughput
FROM otel_logs
WHERE LogAttributes['job'] = 'cesm_timing'
  AND LogAttributes['component'] = 'TOT'
ORDER BY throughput DESC;
```

### Is I/O the bottleneck? (Darshan)

Darshan profiles all POSIX and MPI-IO operations. Enabled automatically via `LD_PRELOAD` (<1% overhead).

**Dashboard panels:** I/O Time Breakdown, Bytes Read/Written, I/O Operations Summary

```sql
SELECT Body
FROM otel_logs
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND LogAttributes['job'] = 'darshan_io'
  AND Body LIKE '%job_id=%'
ORDER BY Timestamp DESC LIMIT 10;
```

Darshan data includes:
- `posix_reads` / `posix_writes` — POSIX operation counts
- `posix_bytes_read` / `posix_bytes_written` — bytes transferred
- `posix_read_time` / `posix_write_time` / `posix_meta_time` — time in I/O (seconds)
- `mpiio_reads` / `mpiio_writes` — MPI-IO operation counts (PnetCDF, parallel I/O)
- `mpiio_bytes_read` / `mpiio_bytes_written` — MPI-IO bytes

**What to look for:**
- **High `posix_read_time` + `posix_write_time`** relative to total run time — I/O bound
- **High `posix_meta_time`** — too many small files or directory operations
- **`mpiio_writes` >> 0** — PnetCDF is active (good for parallel output)
- **`mpiio_writes` == 0** — serial I/O only (potential bottleneck at scale)

### Is the cluster memory-constrained?

```sql
SELECT toStartOfInterval(TimeUnix, INTERVAL 5 minute) as time,
    round(avgIf(Value, MetricName = 'slurm_mem_alloc') /
          avgIf(Value, MetricName = 'slurm_mem_real') * 100, 1) as mem_utilization_pct
FROM otel_metrics_gauge
WHERE ResourceAttributes['cluster'] = 'CLUSTER'
  AND MetricName IN ('slurm_mem_alloc', 'slurm_mem_real')
  AND TimeUnix > now() - INTERVAL 24 HOUR
GROUP BY time ORDER BY time;
```

Consistently >80% = jobs may be swapping or OOM-killing. Check syslog for OOM messages.

---

## 4. Cost

**Dashboards:** Cost — GCP (`/d/cost-gcp`) and Cost — AWS (per-job)

Cost is **not** stored in ClickHouse. Cloud, cluster and per-resource spend come
from each cloud's native tools (Cost Explorer / Billing Reports, by the cluster
tag/label); a Slurm epilog emits raw per-job facts into `job_costs` in the
cloud-native per-job store (GCP: BigQuery, AWS: S3 + Athena), priced by the
`v_job_costs` view. The `climorc cost` CLI is only a manual/backfill helper. See
`shared/cost-monitoring/README.md` for setup and `docs/native-cost-guide.md` for
the native views.

**Per-job cost tables** (BigQuery / Athena):
| Table | Contains |
|---|---|
| `job_costs` | Raw per-job facts (node-seconds, partition, instance type) |
| `v_job_costs` | `job_costs` priced via `instance_prices` (query this for cost) |
| `instance_prices` | Reference on-demand/spot rates per cloud × region × instance type |

### Most expensive jobs (estimated)

```sql
SELECT job_id, cluster, user, instance_type, node_seconds,
    round(est_cost, 2) AS est, round(reconciled_cost, 2) AS reconciled
FROM v_job_costs
WHERE cluster = 'CLUSTER'
ORDER BY est_cost DESC LIMIT 25;
```

### Cost efficiency ($/core-hour)

```sql
SELECT cluster,
    round(sum(reconciled_cost) / (sum(alloc_cpus * elapsed_s) / 3600), 4) AS usd_per_core_hour
FROM v_job_costs
WHERE elapsed_s > 0
GROUP BY cluster ORDER BY usd_per_core_hour DESC;
```

If per-cluster spend is blank in AWS Cost Explorer, the `Cluster` cost-allocation tag has not
been activated in the Billing console (see `../shared/cost-monitoring/README.md`).

## GPTL Timing Attributes

| Attribute | Example | Description |
|---|---|---|
| `case_name` | `my_case` | CESM case name |
| `component` | `TOT`, `ATM`, `LND`, `ICE`, `OCN`, `CPL`, `ROF`, `GLC` | Component |
| `walltime` | `3600.0` | Wall clock time (seconds) |
| `secs_per_mday` | `60.0` | Seconds per model-day |
| `myears_wday` | `3.95` | Model-years per wall-day (higher = faster) |

## Slurm Metrics

| Metric | Description |
|---|---|
| `slurm_cpus_total` | Total CPUs across all nodes |
| `slurm_cpus_idle` | Idle CPUs |
| `slurm_cpu_load` | Aggregate CPU load |
| `slurm_mem_alloc` / `slurm_mem_free` / `slurm_mem_real` | Memory allocation |
| `slurm_account_job_state_total` | Job count by state (RUNNING, PENDING, etc.) |
| `slurm_node_count_per_state` | Nodes by state (idle~, mix, down) |
| `slurm_partition_alloc_cpus` | CPUs allocated per partition |
| `slurm_pending_reason_total` | Why jobs are pending |

## Dashboard-to-Guide Mapping

| Guide Section | Dashboard | Key Panels |
|---|---|---|
| 1. Cluster Status | Cluster Overview | Stats row, Jobs/CPU timeseries, Memory, Nodes, Pending Reasons |
| 2. Job Failures | Job & Case Troubleshooting | CaseStatus Timeline, Successes/Errors, Syslog Errors, Log Viewer |
| 3. Performance: Component | CESM Performance | Component Breakdown, Component Details, Throughput tables |
| 3. Performance: I/O | CESM Performance | I/O Time Breakdown, Bytes Read/Written, I/O Operations |
| 3. Performance: Cross-cluster | CESM Performance | Throughput by Cluster, Load Average by Cluster |
| 3. Performance: Infrastructure | Cluster Overview | CPU Allocation, Memory, Disk I/O, Network I/O |
