# Observability: what a climorc cluster emits

climorc does **not** ship an end-to-end monitoring solution. It makes sure every
cluster emits the logs and metrics needed to build one, cost, performance and error
monitoring included, into **the cloud the cluster runs on**, using the cluster's own
identity. There is no extra service to run and no API key to hand climorc. You
build dashboards and alerts on top with whatever you already use. The cloud consoles
are enough to start, and Grafana works if you want one view across clouds.

This page is the contract: what is emitted, with which labels, and where it lands.
The collector config is `shared/observability/otelcol/collector.yaml.j2`;
`tests/test_otelcol_config.py` checks it against this page.

## Where everything lands

| Signal | GCP | AWS |
|---|---|---|
| Syslog, Slurm daemon logs (all nodes) | Cloud Logging, via the image's **Ops Agent** | CloudWatch Logs `/aws/parallelcluster/<cluster>-*`, via **ParallelCluster** |
| Host metrics | Cloud Monitoring `agent.googleapis.com/*`, Ops Agent, all nodes | Managed Prometheus, head node only (see [gaps](#gaps)) |
| CESM progress, events, errors, timing, build logs | Cloud Logging, log `climorc` | CloudWatch Logs `/climorc/<cluster>/cesm` |
| Job records (a job's start and its end) | Cloud Logging, log `climorc-jobs` → bucket `climorc-jobs-<cluster>-*` | CloudWatch Logs `/climorc/<cluster>/jobs` |
| Slurm metrics (queue, nodes, partitions) | Managed Service for Prometheus | Amazon Managed Prometheus, workspace aliased `<cluster>` |
| Spend | Billing reports, label `cluster` | Cost Explorer, tag `Cluster` |

The CESM-specific rows come from one OpenTelemetry collector on the controller (head
node), configured by `climorc <cloud> cluster configure`. The rest is what each cloud's
own agent already ships. The Terraform that creates the destinations is
`{aws,gcp}/terraform/cesm-hpc/modules/observability`, applied with the cluster.

**One label joins it all.** Every signal carries `cluster` = the cluster's
`cluster_name`. That is the same value the cluster's billed resources carry (GCP
label `cluster`, AWS cost-allocation tag `Cluster`), so telemetry, job records and
spend can be joined on it.

## Logs: streams and fields

Every collector log entry has the attributes `cluster`, `cloud`, `role`
(`controller`) and `stream`. Cloud Logging shows them as entry labels, and on GCP
`resource` is the controller's `gce_instance`. CloudWatch puts them in the JSON message
(`attributes.*`, `resource.*`).

| `stream` | From | Fields |
|---|---|---|
| `cesm_casestatus` | `/shared/cesm/cases/*/CaseStatus` | `case_name`, `event` (`case.build`, `case.run`, …), `status` (`starting`, `success`, `error`), `details` |
| `cesm_timing` | `cases/*/timing/cesm_timing.*` | `case_name`, `component`, `walltime`, `secs_per_mday`, `myears_wday` (throughput) |
| `cesm_event` | archived run logs | `case_name`, `event`: `cam_history_write` (`sim_date`, `kind`, …), `cism_file_write`, `mem_high_water` (`rss_mb`) |
| `cesm_progress` | **live** run directories, `cpl.log.*`; then each finished `cpl.log.*.gz` in full (run dir and archive) | `case_name`, `cesm_version`, `lid` (the segment), `model_date`, `kind`: `tstamp` (`wall_clock`, `dt` = wall seconds for that model day, `avg_dt`) or `memory` (`highwater_mb`, `usage_mb`) |
| `cesm_error` | **live** run directories; then each failed run's `*.log.*.gz` in full | body = signature; `case_name`, `component`, `cesm_version`, `log.file.path`, `log_count` |
| `cesm_build` | decompressed build logs | only the lines that explain a failure (`error`, `undefined reference`, `BUILD FAIL`, MPI library conflicts); `log.file.name`. Whether a build passed is `cesm_casestatus` |
| `cesm` | `/shared/cesm/logs/*.log`, `cesm-init.log` | raw lines |
| `darshan_io` | parsed Darshan profiles | raw lines |
| `job_record` | `/var/log/climorc/job-records.jsonl` | see below |

**Error signatures** (`cesm_error`): `sanitize_state`, `sigsegv`, `sigfpe`,
`mpi_abort`, `killed`, `endrun`, `oom`, `not_found` (FLDLST), `backtrace`,
`slurm_error`, `time_limit`, `node_fail`, and `success` (SUCCESSFUL TERMINATION, so
a clean end is visible too). Each signature is sent **once per file per minute**, with
`log_count`: a NaN storm of thousands of lines arrives as one entry. Read the lines
themselves from `log.file.path` (on Lustre, or the object store once synced).

Raw run logs (`atm.log`, `cesm.log`, …) are **not** shipped. They are large, and
they are already on Lustre and in the object store.

**Progress** (`cesm_progress`): the coupler logs one `tStamp_write` and one
`memory_write` line per model day. They give progress, throughput (SYPD = 86400 /
`dt` / 365), ETA against the job's `start` record, and memory, while the run is
going. Two short lines per simulated day: about 15 MB for 100 simulated years.

**Finished runs are read twice, on purpose.** The moment the model ends, `case.run`
gzips every run-directory log and deletes the plain file, so the lines written after
the collector's last poll (the final model day; for a short run, all of it) exist only
in the `.gz`. The collector reads each finished `.gz` once more, in full: coupler logs
where a failed run leaves them and where `st_archive` puts them, and a failed run's
component logs for error signatures. So a model day's progress lines usually arrive
twice, and a log's signatures twice, the second time with `log.file.name` ending in
`.gz`. Readers key progress by case, `lid`, `kind` and `model_date`, and for error
counts take the `.gz` entry's (the whole file) over the live one's for the same log.
This doubles the progress volume (about 30 MB per 100 simulated years).

### Job records

JSON records per Slurm job, written every 5 minutes by `climorc-job-records` (cron,
from `sacct`): `start` when the job is first seen running, `end` when an attempt ends
(a requeued job has one per attempt). The `start` record is what is left of a job
whose cluster is lost mid-run; the `end` records are the raw material for per-job
cost. Every record carries `job_key` = `<cluster>/<job id>/<first submit, UTC>`,
which is unique for good: Slurm job ids restart when a cluster is recreated. A
job's CESM logs are named `<job id>.<yymmdd-hhmmss>` (CIME's LID), so the job id
links a record to its progress lines.

```json
{"event": "start", "job_key": "cesm-usc1b/1234/20261223T101502Z", "job_id": "1234",
 "cluster": "cesm-usc1b", "cloud": "gcp",
 "partition": "h4d", "instance_type": "h4d-standard-192", "user": "alice",
 "account": "climate", "job_name": "run.my_case", "submit": "...", "start": "...",
 "alloc_nodes": 4, "alloc_cpus": 768, "node_list": "cesmusc1b-h4d-[0-3]",
 "timelimit_s": 86400, "work_dir": "/shared/cesm/cases/my_case", "restarts": 0,
 "case": "my_case", "compset": "...", "grid": "...", "mach": "gcp-cluster-toolkit",
 "stop_option": "nyears", "stop_n": "5", "resubmit": "3", "continue_run": "FALSE",
 "run_startdate": "0001-01-01"}
```

The case fields come from `env_case.xml` / `env_run.xml` in the job's working
directory, so they are present for CESM `case.run` jobs only.

```json
{"event": "end", "job_id": "1234", "cluster": "cesm-usc1b", "cloud": "gcp", "partition": "h4d",
 "instance_type": "h4d-standard-192", "user": "alice", "account": "climate",
 "job_name": "run.my_case", "state": "COMPLETED", "exit_code": "0:0",
 "submit": "...", "start": "...", "end": "...", "elapsed_s": 3600,
 "alloc_nodes": 4, "alloc_cpus": 768, "node_seconds": 14400,
 "node_list": "cesmusc1b-h4d-[0-3]", "restarts": 0}
```

There is no price in either. **Per-job compute cost = `node_seconds / 3600` × the instance
type's hourly rate**, priced when you read it, so nothing goes stale when prices
change. It is an estimate: compute only, on-demand rates. How it is worked out, per
job and per cluster, and how it compares with the bill: [cost.md](cost.md).

Job records need Slurm accounting (`slurmdbd`). GCP clusters have it. On AWS it is
`accounting: true` in `clusters.yaml`. Without it the writer logs the `sacct` error to
`/var/log/climorc/job-records.err` and writes nothing. History from before the writer
was installed: `sudo climorc-job-records --since 2026-01-01T00:00:00` on the controller.

### Job history (the full Slurm accounting data, kept for good)

The log records above are a summary and expire with their log group. The complete
accounting data (every job, every attempt, every step with its memory, CPU and disk
use, and every node event) goes to the cluster's **data bucket**, which outlives the
cluster, on the same 5-minute run:

```
<bucket>/slurm/cluster=<cluster>/jobs/<first submit UTC>_<job id>.json   one JSON line per job
<bucket>/slurm/cluster=<cluster>/node-events/<YYYY-MM-DD>.json           one JSON line per event
```

A job file holds `job_key`, `cluster`, `cloud`, `job_id`, `submit`, `case`,
`attempts`, and `sacct`: the job's `sacct --json` objects verbatim, one per attempt,
steps included, so nothing is dropped and the schema follows the cluster's Slurm
version. A later attempt rewrites the file. Node events are `sacctmgr show event`
rows (power-ups and -downs, drains, failures with their reasons) by the day they
started, with lower-case keys (`node_name`, `time_start`, `state`, `reason`, …) and
`cluster`. A busy cluster's year is a few MB. Nothing expires.

`cluster-teardown-check` runs `climorc-job-records --flush` (which uploads whatever
the bucket lacks, and is also the backfill for history from before the writer) and
fails while anything is missing, so a destroy never loses it.

**Querying it.** Two long-lived Terraform roots hold the tables, metadata only:
`climorc tf apply aws-job-history` (Glue/Athena, workgroup `climorc-job-history`)
and `climorc tf apply gcp-job-history` (BigQuery, one dataset per bucket location,
e.g. `climorc_job_history_eu`). Each has `jobs` (one row per job, `sacct` as JSON),
`job_attempts` (a view: one row per attempt with state, start, end, `elapsed_s`,
`nodes`, `node_seconds`, and the attempt as JSON) and `node_events`. They list every
cluster in clusters.yaml, so re-apply after adding one; keeping a destroyed
cluster's entry keeps its history in the tables. A query is billed by the bytes it
reads, which here rounds to nothing.

### A cluster lost mid-run

Everything above is shipped within about a minute of being written, so it outlives
the cluster. For a job running when its cluster went away you still have: its
`start` record (who, which case, how many nodes of which type, from when, how far it
was meant to go), its progress up to the last model day logged, its error
signatures, the nodes' host metrics and syslog, and the bill. Cost so far = nodes ×
rate × (last progress line − `start`). What is lost is its `end` record and any
output not yet synced off Lustre.

## Metrics

| Source | Names | Labels |
|---|---|---|
| Slurm exporter ([rivosinc/prometheus-slurm-exporter](https://github.com/rivosinc/prometheus-slurm-exporter)) | `slurm_node_count_per_state`, `slurm_cpus_total`, `slurm_cpus_idle`, `slurm_partition_alloc_cpus`, `slurm_pending_reason_total`, `slurm_partition_job_state_total`, `slurm_user_state_total`, … (its per-job `slurm_job_alloc_*` series are dropped) | `cluster`, `cloud`, `role`, plus the exporter's own |
| Host, AWS head node | `system_cpu_utilization` (averaged over cores, by `state`), `system_memory_utilization`, `system_cpu_load_average_*`, `system_filesystem_utilization` (`/`, `/shared`), `system_network_*` | `cluster`, `cloud`, `role`, `instance` |
| Host, GCP (Ops Agent) | `agent.googleapis.com/cpu/utilization`, `.../memory/percent_used`, … (PromQL: `agent_googleapis_com:memory_percent_used`) | `instance_id`; filter in Metrics Explorer on the VM labels `cluster` (compute nodes) or `slurm_cluster_name` |

Every collector series is scraped every 60 s and carries **no job id**, so the number
of series is fixed by the cluster's shape, whatever the number of jobs.

## Cost

| Question | Where |
|---|---|
| What did this cluster cost (billed, incl. storage and network)? | GCP **Billing → Reports**, group by label `cluster`. AWS **Cost Explorer**, group by tag `Cluster` (activate the tag once under Billing → Cost allocation tags) |
| Alert me before it overspends | Per-cluster budget: `climorc tf apply <cloud>-cost-<alias>` (`{aws,gcp}/cost-monitoring/deployments/cluster`) |
| What did each job / user / case cost? | Job history × instance rates: [cost.md](cost.md#job-cost) |
| What does the cluster cost with no jobs running? | Its fixed resources × their rates: [cost.md](cost.md#cluster-cost) |

Billing is always on and needs nothing from climorc beyond the label/tag, so it is the
dashboard for a long-running cluster's spend. It lags by about a day. Job records fill
in who and what, within minutes. The formulas, worked examples, which resources
carry the tag/label, and how to read billed against estimated: [cost.md](cost.md).

**What it costs to emit.** Logs are kept 30 days, so their cost follows throughput,
not history. Job records are about 1 KB per event and kept 400 days in their own small
stream, which keeps queries over them cheap. Metrics have a fixed series count.
Nothing here grows with the number of finished jobs except the job records, and
nothing grows with simulated time except the two progress lines per model day.

**Only recent data is shipped.** On its first run on a cluster with history, the
collector skips files untouched for 7 days, and nothing older than 13 days leaves
the controller on either cloud (CloudWatch refuses entries over 14 days old, and its
exporter would retry the whole batch, writing its accepted entries again). A cluster's older runs
stay on Lustre and in the object store; this is a monitoring feed, not an archive.

## Looking at it

**GCP.** Logs Explorer: `logName="projects/<project>/logs/climorc" labels.cluster="<cluster>" labels.stream="cesm_error"`.
Job records with SQL: open the `climorc-jobs-<cluster>-*` bucket in **Log Analytics**
(upgrade the bucket once), then for example:

```sql
SELECT JSON_VALUE(json_payload.user) AS user,
       SUM(CAST(JSON_VALUE(json_payload.node_seconds) AS INT64)) / 3600 AS node_hours
FROM `<project>.global.climorc-jobs-<cluster>-<suffix>._AllLogs`
WHERE JSON_VALUE(json_payload.event) = 'end'
GROUP BY user ORDER BY node_hours DESC
```

Metrics: **Metrics Explorer** → PromQL, e.g. `sum by (state) (slurm_node_count_per_state{cluster="<cluster>"})`.

**AWS.** Logs Insights on `/climorc/<cluster>/jobs`:

```
filter event = "end" | stats sum(node_seconds)/3600 as node_hours by user, instance_type | sort node_hours desc
```

and on `/climorc/<cluster>/cesm`: `filter attributes.stream = "cesm_error" | stats sum(attributes.log_count) by body, attributes.case_name`.
Metrics: the workspace's query URL is the Terraform output `observability.prometheus_query_url`.

### Grafana (optional)

One Grafana can show both clouds. High level:

1. **GCP metrics**: add a *Google Cloud Monitoring* data source with a service account
   holding `roles/monitoring.viewer`, and use its PromQL mode for both the Slurm metrics
   and the Ops Agent host metrics. Alternatively, add a Prometheus data source
   pointed at the Managed Service for Prometheus frontend.
2. **GCP logs**: add the *Google Cloud Logging* data source (`roles/logging.viewer`).
   For job-record SQL, link the job-record bucket to a BigQuery dataset and use the
   *BigQuery* data source.
3. **AWS metrics**: add a *Prometheus* data source with the workspace's query URL and
   **SigV4** auth (service `aps`), using a role with `aps:QueryMetrics`.
4. **AWS logs**: add a *CloudWatch* data source (Logs Insights queries above) with
   `logs:StartQuery`/`GetQueryResults` on `/climorc/*`.
5. **Spend**: GCP billing export to BigQuery → BigQuery data source, grouped by
   `labels.cluster`. AWS has no free Cost Explorer data source: use the console, or a
   Cost and Usage Report in Athena.

Template variables: make `cluster` a variable everywhere, since every source carries it.

## Gaps

- **AWS compute nodes send no host metrics** (memory in particular): neither the
  image nor ParallelCluster runs a collector there. EC2's own CPU/network/disk metrics
  exist per instance, and OOM kills reach CloudWatch through syslog. This was already
  the case before; closing it means baking the collector into the AMI.
- **Not everything carries the cluster tag/label**: the data bucket and (on AWS) the
  head node do, but the AWS accounting database, a Terraform-managed FSx, GCP Lustre
  and the GCP controller do not, so they show up unattributed in billing
  ([cost.md](cost.md#the-bill)).
- CESM events (`cesm_event`) come from archived logs, so they appear after a
  successful run is archived. Errors come from the live run directory.

## Before this

Up to v0.4.0 climorc shipped a ClickHouse Cloud + Grafana stack (collectors writing to
ClickHouse, a start/stop command for it, dashboards and a query guide). It is
preserved at
[v0.4.0/observability](https://github.com/stardust-initiative/climorc/tree/v0.4.0/observability)
for anyone who wants it.
