# Observability & cost stack

Every CESM cluster ships **metrics and logs** into one ClickHouse Cloud instance,
surfaced by Grafana; **cost** comes from each cloud's native billing plus a small
per-job store (BigQuery / Athena), also surfaced by Grafana. This is the orientation doc: what the stack
is, where each piece lives, and how it's set up. For **querying** it (the large
catalog of "how do I find X" SQL), read [GUIDE.md](GUIDE.md). For the **cost
subsystem internals**, read
[../shared/cost-monitoring/README.md](../shared/cost-monitoring/README.md).

## The whole picture

```
          metrics + logs                              per-job cost
  OTel Collector (head + compute)            Slurm epilog → job_costs
  shared/observability/otelcol/*.yaml        {aws,gcp}/cost-monitoring/ (Terraform)
  installed by Ansible observability-*       store: BigQuery (GCP) / S3 + Athena (AWS)
            │                                            │
            ▼                                            ▼
     ClickHouse Cloud                           v_job_costs view
   otel_metrics_*, otel_logs                             │
            └──────────────► Grafana ◄───────────────────┘
               (observability/grafana/dashboards/*.json)

  Cloud / cluster / per-resource spend: native consoles (Cost Explorer, Billing Reports)
```

## Where each piece lives

| Piece | Path | Role |
|---|---|---|
| Collector configs | `shared/observability/otelcol/{head-node,compute}.yaml` | OTel Collector receivers/processors/exporters → ClickHouse |
| Collector install | `shared/ansible/roles/observability-base`, `observability-config` | Install agents + render `/etc/otelcol/*.yaml` (see [ansible README](../shared/ansible/README.md)) |
| Package + secrets | `{aws,gcp}/ansible/roles/{aws,gcp}-packages`, `{aws,gcp}-secrets` | Install the collector package; render `/etc/default/otelcol` from the cloud secret store |
| Per-job cost | `shared/cost-monitoring/` | Slurm cost epilog + instance-price reference |
| Cost infrastructure | `{aws,gcp}/cost-monitoring/` | Terraform: per-job store (BigQuery / Athena) + native budgets |
| Dashboards | `observability/grafana/dashboards/*.json` | `cluster-overview`, `job-troubleshooting`, `cesm-performance`, `cost-gcp`, `cost-aws` |
| Query guide | `observability/GUIDE.md` | How to answer health / failure / performance / cost questions |
| Manual cost CLI | `climorc cost` (`climorc/cost.py`) | Backfill/inspection only — routine per-job ingest is the Slurm epilog |

## Tables (ClickHouse)

`otel_metrics_gauge`, `otel_metrics_sum`, `otel_logs` (telemetry);
every row carries `cluster`, `cloud` and `role`. Schema details:
[GUIDE.md § Stack](GUIDE.md). The per-job cost tables (`job_costs`, `v_job_costs`) live
in BigQuery / Athena, not ClickHouse — see
[../shared/cost-monitoring/README.md](../shared/cost-monitoring/README.md).

## Setting it up

- **Telemetry** is configured per cluster by the Ansible `observability-*` roles
  when you run `climorc {aws,gcp} cluster configure <cluster>`. The collector endpoint and
  credentials come from the cloud secret store via the `*-secrets` role.
- **Cost** is a one-time setup per cloud: apply the `{aws,gcp}/cost-monitoring/`
  Terraform and install the Slurm epilog. Full steps:
  [../shared/cost-monitoring/README.md](../shared/cost-monitoring/README.md).
- **Dashboards** in `grafana/dashboards/` are imported into Grafana Cloud
  (`https://<org>.grafana.net`).

## Cost control — start/stop ClickHouse per observed job

ClickHouse Cloud bills mostly for **compute**, and the collectors insert
continuously, which would otherwise pin the service "on" 24/7 (an *idle* service
auto-resumes on any query/insert). We don't run observability for every job — so
the service is kept **stopped** and started only for a long job you want to
observe or an active Grafana debug session:

```bash
climorc observe start    # BEFORE starting the long job — see below
sbatch ...              # run the job you want to observe
#   ... debug in Grafana; dashboards are manual-refresh only ...
climorc observe stop     # when done — ends compute billing
climorc observe status   # running | idle | stopped | starting | ...
```

A **stopped** service bills ~$0 compute and, unlike an idle one, is **not** woken
by the collectors' inserts — they simply fail and are dropped. Credentials are a
ClickHouse Cloud org API key in `.env` (`CLIMORC_OBSERVE_*`, see `.env.example`).

**Tier / sizing.** A **Scale, single replica, 12 GiB / 3 vCPU** service is a good
starting point. Ingest from a few dozen nodes (~10k rows/s) is light for ClickHouse —
the constraint is query memory, and the dashboards are time-bounded and filtered, so
12 GiB is comfortable. There is **no start-up backlog**: stopped-service inserts are dropped
(not buffered), so a start ingests only from that moment forward. The collector
`batch` processors are sized (5000 rows / 30s) to keep insert part-count low so a
single replica isn't merge-bound with all nodes fanning in. Move to **2+ replicas**
only if a real job shows query `MEMORY_LIMIT_EXCEEDED` or merge lag (growing
`system.parts` / `delayed_inserts`) — that's the only reason to exceed the
single-replica cap; HA is rarely needed for a telemetry store.

**Start *before* the job.** Only the ClickHouse service stops — `otelcol` keeps
tailing logs and advances its read offset regardless, so any log lines written
while the service is stopped are dropped and **not** re-read on restart. Start
observing before the job begins and its logs/metrics are captured in full.

**Collectors must tolerate ClickHouse being down.** The otelcol ClickHouse
exporter runs `create_schema: false` (see `otelcol/*.yaml`). With `create_schema:
true` the exporter does a *blocking* connect + `CREATE TABLE` at startup, which
fails hard when ClickHouse is stopped — systemd then restart-loops the collector
into a `failed` state, so a reboot or a config push (Ansible `--tags
observability`) while stopped would leave telemetry dead. With it `false` the
collector always starts; a running collector already tolerates ClickHouse being
down (inserts retry, then drop). Tables are pre-created — if the schema ever
needs changing, flip to `true` transiently while ClickHouse is running.

**Data emitted while stopped:**

- *Metrics/logs* during a stop are lost by design (you weren't observing).
- *Billing* is native (Cost Explorer / Cloud Billing) and unaffected by a stop.
- *Per-job cost rows* go to the native per-job store (BigQuery / Athena), not
  ClickHouse; for periods before the epilog was installed, **backfill on demand**
  with `climorc cost backfill` from `sacct`. See
  [shared/cost-monitoring/README.md](../shared/cost-monitoring/README.md).
