# Cost Monitoring

**Native billing + a per-job adapter.** Cloud spend, per-cluster cost, and per-resource
cost are read from each cloud's **native** tools (AWS Cost Explorer + Budgets, GCP Billing
Reports + Budgets), grouped by a cluster **tag/label**. The only thing no cloud tool
provides — **per-Slurm-job cost** — is the one small pipeline here.

- **How to view cost natively (both clouds) + how tags wire it:** [../../docs/native-cost-guide.md](../../docs/native-cost-guide.md)
- **Deploy the per-job adapter:** [../../docs/cost-monitoring-go-live.md](../../docs/cost-monitoring-go-live.md)

```
Cloud/cluster/resource cost → native console (Cost Explorer / Billing Reports), by tag/label
Per-job cost               → Slurm epilog → job_costs → v_job_costs → Grafana (cost-gcp)
```

## Layout

| Path | Contents |
|---|---|
| `{aws,gcp}/cost-monitoring/modules/slurm-jobs` | Per-job store (AWS: S3+Athena/Glue · GCP: BigQuery) + `v_job_costs` pricing view |
| `{aws,gcp}/cost-monitoring/modules/budget` | Native budget/alerts, filtered by the attribution tag/label |
| `{aws,gcp}/cost-monitoring/deployments/{account,project}` | Deploy the per-job store once |
| `{aws,gcp}/cost-monitoring/deployments/cluster` | Per cluster: budget + epilog write-access. A template: `climorc tf list` shows one `<cloud>-cost-<alias>` root per cluster in clusters.yaml |
| `shared/cost-monitoring/adapters/` | Base-vs-adapter model + the Slurm emitter (`slurm/cost_epilog.sh`) |
| `shared/cost-monitoring/instance_prices.csv` | Instance-price reference (loaded into BigQuery / Athena) |
| `observability/grafana/dashboards/cost-gcp.json` | Per-job dashboard, parameterized by `cluster` + `job` |

## Why native for billing

Cost Explorer and Billing Reports already compute cloud/cluster/per-resource spend —
always-on, free, with native budgets/alerts. Re-deriving that in a custom pipeline (CUR /
BigQuery export → Athena/BigQuery → Grafana) is redundant and adds friction
(org policies on the CUR, export linking, extra datasources). So billing stays
native; only per-job is custom. See [adapters/README.md](adapters/README.md) for the
generic-base-vs-scheduler-adapter model (add a non-Slurm adapter the same way).

## Requirements (any approach)

- **Cost-allocation tags/labels** — per-cluster attribution needs the `Cluster` tag (AWS) /
  `cluster` label (GCP) on resources. Compute is tagged; storage isn't yet; networking is
  shared per-region (see the guide).
- **Slurm accounting** — per-job cost needs `slurmdbd`. GCP clusters have it. On AWS it is
  opt-in per cluster via the `create_accounting_db` + `enable_slurm_accounting` tfvars
  (a cluster without them emits no per-job cost).

## Accuracy notes

- Per-job cost = `node_seconds × on-demand rate`; a compute-only estimate, always less than
  the cluster's billed total. Spot is priced at on-demand. Prices are the hand-maintained
  `instance_prices.csv` seed — reload on change.
