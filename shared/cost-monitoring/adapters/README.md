# Cost-monitoring adapters

Cost monitoring is split into a **generic base** and optional **workload adapters**, so
it works for any cluster type (and non-cluster workloads), not just HPC.

## Generic base (always applicable)

- **Billing export** — cloud spend queried in place (BigQuery / Athena), attributed by a
  configurable label/tag (`attribution_label`, default `cluster` — set it to `team`,
  `project`, `environment`, … for non-cluster attribution).
- **Budgets** — native budget + alerts, filtered by that same label.

This layer knows nothing about the workload. It monitors cost for whatever is running.

## Workload adapters (opt-in)

An adapter reconstructs **per-unit-of-work** cost (which cloud billing can't attribute on
its own) and reconciles it against billed spend. Each adapter is one scheduler's emitter +
a matching data-plane module; a cluster deploys the adapter that matches its scheduler, or
none.

| Adapter | Emitter | Data-plane module | Unit of work |
|---|---|---|---|
| `slurm/` | `adapters/slurm/cost_epilog.sh` (EpilogSlurmctld) | `{aws,gcp}/cost-monitoring/modules/slurm-jobs` | a Slurm job |

**Adding an adapter** (e.g. PBS/LSF, or a non-batch/k8s per-workload model): add
`adapters/<name>/` with its emitter, a `modules/<name>-…` data-plane module mirroring
`slurm-jobs` (records table + pricing view over `instance_prices`), and wire it into a
per-cluster deployment. The base billing/budgets and the `instance_prices` reference are
shared across adapters.
