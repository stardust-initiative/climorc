# CESM on GCP Cluster Toolkit

This configuration deploys a cost-optimized, auto-scaling HPC environment for
running the Community Earth System Model (CESM) on Google Cloud using the
[Cluster Toolkit](https://cloud.google.com/cluster-toolkit/docs/overview)
(`gcluster`) with Slurm, Managed Lustre, and Cloud RDMA.

This README is the deploy-oriented companion to
[ARCHITECTURE.md](ARCHITECTURE.md), which is the full infrastructure deep dive
(network, compute, storage, IAM, blueprint, cost). Start here to deploy; go there
for how it all fits together. Account/CLI setup lives in [gcp/README.md](../../README.md).

## Architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                                  VPC (cesm-vpc)                                │
│  ┌──────────────────────────┐     ┌──────────────────────────────────────────┐│
│  │      Slurm Controller     │     │            Compute Nodes (0-N)           ││
│  │   n2-standard-32          │     │   h4d-standard-192 (default, Cloud RDMA) ││
│  │   - Slurm control plane   │     │   h3-standard-88  / c2d-highcpu-112      ││
│  │   - IAP SSH access        │     │   - auto-scaled 0→max by Slurm           ││
│  └────────────┬─────────────┘     └───────────────────┬──────────────────────┘│
│               │                                        │                       │
│               │         ┌──────────────────────┐       │                       │
│               └─────────┤  Managed Lustre       ├───────┘                       │
│                         │  /shared (DDN EXAScaler) │                             │
│                         └──────────┬───────────┘                               │
└─────────────────────────────────────┼──────────────────────────────────────────┘
                                      │
                           ┌──────────┴──────────┐
                           │        GCS          │
                           │   Input / Output    │
                           └─────────────────────┘
```

## Features

- **Cost-Optimized**: compute partitions scale to 0 when idle — you pay for
  compute only while jobs run.
- **Cloud RDMA**: h4d-standard-192 with RDMA for low-latency MPI; h3 and c2d
  partitions as availability fallbacks.
- **Managed Lustre**: high-performance shared `/shared` filesystem.
- **Auto-Scaling**: Slurm scales each partition from 0 to its max on demand.
- **Keyless access**: IAP tunneling for SSH — no public IPs, no key distribution.

## Prerequisites

Full setup (SDK, quota, state bucket, deploy keys) is in
[gcp/README.md](../../README.md). In short:

- Google Cloud SDK (`gcloud`), authenticated (`climorc gcp login`).
- Cluster Toolkit (`gcluster`) — see the minimum-version note in
  [`deploy.sh`](deploy.sh) (it targets slurm-gcp 6.12 / Rocky 9).
- Terraform.
- Required project APIs enabled and quota for the target machine family
  (h4d/h3/c2d).
- A GCS state bucket named `{prefix}-tfstate` (see the state-bucket section in
  [gcp/README.md](../../README.md)).

## Configuration

A cluster's inputs come from its entry in `clusters.yaml`: `climorc` renders the
deployment root (`terraform.tfvars`, `backend.tf`, the gcluster blueprint) into the
workspace, deriving everything it can from the zone. Values to override go in the
entry's `tfvars:` (base infrastructure) or `blueprint_vars:` (cluster layer):

```bash
climorc clusters add <alias> -z <zone> --write   # an entry from what the zone offers
climorc clusters render <alias>                  # review the rendered root
```

Set `CLIMORC_PREFIX` (and the `prefix`/`PREFIX` mirrors) so `{prefix}-*` bucket
names resolve to yours. See [docs/CONFIGURATION.md](../../../docs/CONFIGURATION.md)
for the full variable reference and where each value belongs.

## Deployment

Clusters are deployed through the `climorc` CLI, which chains `gcluster` and the
Ansible provisioning layer (Terraform provisioners are **not** used):

```bash
# Clusters are selected by their clusters.yaml alias.
climorc gcp cluster create <alias>    # generate Terraform from the blueprint (gcluster)
climorc gcp cluster deploy <alias>    # deploy the cluster + run Ansible provisioning
climorc gcp cluster destroy <alias>   # tear the cluster down

climorc gcp cluster --help         # full list of cluster commands
```

The lower-level [`deploy.sh`](deploy.sh) wrapper (`create` / `deploy` / `destroy`
/ `status` / `ssh`) is what the CLI drives; you can call it directly for a
single deployment dir. Cluster **lifecycle** guardrails (teardown checks, prod
confirmation) are documented in
[docs/cluster-create.md](../../../docs/cluster-create.md) and
[docs/cluster-teardown.md](../../../docs/cluster-teardown.md).

At boot the baked image runs a pure-stub `init_cesm.sh` (create `/shared/cesm`,
install CESM 2.1.5, stop); **Ansible installs everything else** — so a controller
rebuild must be followed by `climorc gcp cluster configure <alias>`. See
[shared/ansible/README.md](../../../shared/ansible/README.md).

## Usage

```bash
# Connect to the controller (IAP tunnel + SSH)
climorc gcp cesm ssh

# Cluster + job status
climorc gcp cesm status

# NTASKS recommendation for a compset/resolution
climorc gcp cesm suggest-tasks B1850 f19_g17               # default cluster + partition
climorc gcp cesm suggest-tasks B1850 f19_g17 -c <alias>    # another cluster's defaults

# On the controller: check partitions and submit
sinfo                       # the default partition is marked with '*'
squeue
```

The end-to-end run workflow (case create → build → submit → sync output to GCS)
is in [gcp/README.md](../../README.md) and the e2e runbook
[docs/gcp-e2e-test.md](../../../docs/gcp-e2e-test.md).

## Storage

- **Managed Lustre** mounts at `/shared` — the shared CESM tree (`cesm/`,
  `inputdata/`, `cases/`). Ephemeral: destroyed with the cluster, so sync output
  to GCS before teardown (`cluster-teardown-check` enforces this).
- **GCS** (`{prefix}-model-data-<region>`) holds input data and archived output
  under `input/` and `output/runs/`. Mounted on analysis workstations via gcsfuse.
- Cross-region/cross-cloud replication into the central sink is handled by the
  Storage Transfer jobs in [`bucket-sync/`](../../../bucket-sync/) — see
  `climorc bucket-sync`.

## File Structure

```
gcp/terraform/cesm-hpc/
├── deployment-main.tf         # Shared root wiring (symlinked per deployment)
├── deploy.sh                  # gcluster wrapper (create/deploy/destroy/status/ssh)
├── modules/
│   ├── apis/                  # Project API enablement
│   ├── networking/            # VPC, subnets, Cloud NAT, PSC
│   ├── firewall/              # Firewall rules
│   ├── iam/                   # Service accounts (compute + workstation)
│   ├── storage/               # GCS buckets, Managed Lustre
│   ├── observability/         # Job-record log bucket + sink (docs/observability.md)
│   └── cluster/               # Slurm controller + compute partitions
├── configs/                   # CESM CIME XML (config_machines*, config_compilers) incl.
│   │                          #   -cesm22 variants; the batch XML is rendered per cluster
├── ARCHITECTURE.md            # Infrastructure deep dive
└── README.md                  # This file
```

## Compute: partitions

| Partition | Notes |
|---|---|
| `h4d` (default) | Cloud RDMA; best performance, may be stock-constrained |
| `h3` | 200 Gbps networking; availability fallback |
| `c2d` | widest availability; last-resort fallback |

Machine types and core counts per family live in
[`climorc/machines.py`](../../../climorc/machines.py). Zones differ in which families
they offer, and offerings change: check with `climorc gcp partitions list -z <zone>`.

Changing the default partition is done **in place** on the running controller,
then reflected in the repo — see the runbook in [AGENTS.md](../../../AGENTS.md)
("Changing the Default GCP Partition").

## Troubleshooting & Cost

- **Failure triage** (crashes, NaNs, cross-cloud divergence): per-cloud log
  locations are in [ARCHITECTURE.md](ARCHITECTURE.md) and
  [gcp/README.md](../../README.md).
- **A renamed VPC can deadlock on firewalls**: Terraform cannot delete the old network
  while its firewall rules still reference it. Delete those firewall rules out-of-band
  (`gcloud compute firewall-rules delete …`), then re-apply.
- **Cost estimation** (compute/storage, monthly examples, optimization tips) is in
  [ARCHITECTURE.md](ARCHITECTURE.md#cost-estimation).

## Cleanup

```bash
climorc gcp cluster destroy <alias>    # runs the teardown guardrails
```

Prod teardown requires human confirmation (prod is shared). Data buckets keep
`prevent_destroy` — the only data lost on destroy is unsynced output on the
ephemeral Lustre filesystem.

## References

- [Cluster Toolkit Documentation](https://cloud.google.com/cluster-toolkit/docs/overview)
- [CESM Documentation](https://www.cesm.ucar.edu/models/cesm2/)
- [Managed Lustre](https://cloud.google.com/managed-lustre/docs/overview)
- [Cloud RDMA / H4D VMs](https://cloud.google.com/compute/docs/accelerator-optimized-machines#h4d_vms)
