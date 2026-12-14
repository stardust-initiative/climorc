# Cost Monitoring — Go-Live Runbook

Brings the native cost stack from repo to live per-cloud dashboards. Native + always-on:
cloud billing is queried in place (BigQuery / Athena); the Slurm epilog writes per-job
records; **no ClickHouse for cost**. Read
[`shared/cost-monitoring/README.md`](../shared/cost-monitoring/README.md) for the
architecture (generic base + scheduler adapters). Written to be followed in *your own*
accounts — substitute your values.

> **Scope.** This runbook covers **only the per-job adapter**. Cloud / cluster / per-resource
> cost is **native** — see [native-cost-guide.md](native-cost-guide.md) (Cost Explorer +
> Budgets / Billing Reports + Budgets). Per-job needs **Slurm accounting** on the cluster.

## 1. Once per account/project — the per-job store

```bash
# GCP: BigQuery per-job dataset/tables/view
climorc tf apply gcp-cost-project
bq load --source_format=CSV --skip_leading_rows=1 --replace \
  <project>:cost_monitoring.instance_prices shared/cost-monitoring/instance_prices.csv

# AWS: self-contained S3 + Athena/Glue per-job store
climorc tf apply aws-cost-account
aws s3 cp shared/cost-monitoring/instance_prices.csv s3://<bucket>/instance_prices/
#   run the shipped v_job_costs named query once (Athena console or start-query-execution)
```

**Billing (native, not here):** set up cluster cost views + budgets per
[native-cost-guide.md](native-cost-guide.md) — activate the AWS `Cluster` cost-allocation
tag, group Billing Reports by the GCP `cluster` label.

## 2. Per cluster — budget + per-job access

```bash
# GCP: budget + grant the controller SA BigQuery write
climorc tf apply gcp-cost-<alias>      # one per GCP cluster in clusters.yaml
# AWS: budget + attach the epilog-write policy to the cluster node role
climorc tf apply aws-cost-<alias>      # one per AWS cluster in clusters.yaml
```

Each is rendered from the `{aws,gcp}/cost-monitoring/deployments/cluster` template with its
own state prefix (`<cloud>/cost-monitoring/<alias>`). climorc fills the cluster's name and
project (GCP) or region and profile (AWS). The rest goes in
`<config root>/terraform/<cloud>-cost-<alias>/terraform.tfvars`; see the template's
`terraform.tfvars.example`.

Then install the **Slurm adapter** emitter on the controller:
```bash
sudo install -m0755 shared/cost-monitoring/adapters/slurm/cost_epilog.sh /usr/local/sbin/cost_epilog.sh
# /etc/default/cost-epilog: start from `climorc cost epilog-env --cluster <name>`
#   (COST_CLOUD, COST_CLUSTER and COST_PARTITION_INSTANCE, the partition -> instance
#   type map; without it every job prices as `unknown`), then add the sink:
#   COST_BQ_TABLE=<project>:cost_monitoring.job_costs   (AWS: COST_S3_URI=s3://<bucket>/per-job)
# slurm.conf: EpilogSlurmctld=/usr/local/sbin/cost_epilog.sh  → scontrol reconfigure
```

**Backfill** pre-epilog history (optional): `sacct -a -X -P --noheader --format=… | climorc cost
backfill --cluster <name>` (→ BigQuery; `--cloud aws --s3-uri …` for AWS).

## 3. Grafana (always-on, no ClickHouse)

1. Add a **BigQuery** datasource (`grafana-bigquery-datasource`, GCP SA with BigQuery read)
   and an **Athena** datasource (`grafana-athena-datasource`, AWS creds + the `cost-monitoring`
   workgroup).
2. Import `observability/grafana/dashboards/cost-{gcp,aws}.json`, select the datasource. The
   **Cluster** and **Job** variables drive per-cluster/per-job filtering.

## Verify

```sql
-- GCP (BigQuery)
SELECT cluster, COUNT(*) jobs, ROUND(SUM(est_cost),2) usd FROM cost_monitoring.v_job_costs GROUP BY cluster;
-- AWS (Athena, workgroup cost-monitoring, database cost_monitoring)
SELECT cluster, COUNT(*) jobs FROM v_job_costs GROUP BY cluster;
```

Billing panels populate once the export/CUR has data (hours of lag on first run).

## Known constraints

- Per-job estimates use `node_seconds × on-demand rate`; spot is priced at on-demand until
  reconciliation. Prices are a hand-maintained seed (`instance_prices.csv`) — reload on change.
- AWS CUR creation may be blocked by an org SCP (`create_cur_export=false` + existing CUR).
- Grafana datasource + dashboard setup needs Grafana-admin access (a service-account token +
  cloud creds for the datasources).
