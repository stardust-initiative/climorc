# climorc

[![Climorc CI](https://github.com/stardust-initiative/climorc/actions/workflows/climorc.yml/badge.svg)](https://github.com/stardust-initiative/climorc/actions/workflows/climorc.yml)
[![Infra Validation](https://github.com/stardust-initiative/climorc/actions/workflows/infra.yml/badge.svg)](https://github.com/stardust-initiative/climorc/actions/workflows/infra.yml)
[![Security](https://github.com/stardust-initiative/climorc/actions/workflows/security.yml/badge.svg)](https://github.com/stardust-initiative/climorc/actions/workflows/security.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)

A CLI tool for managing CESM (Community Earth System Model) workloads on cloud HPC infrastructure. Supports both AWS ParallelCluster and GCP Cluster Toolkit.

**Project status: beta.** Actively developed and used in production for real
science runs on both clouds. The CLI surface is stable in practice but not yet
covered by a compatibility guarantee, and there is no tagged release — pin a
commit if you need reproducibility.

## Who this is for

You want to run CESM on cloud HPC and you are willing to own cloud
infrastructure to do it. Concretely, `climorc` fits if:

- You have (or can create) an AWS or GCP account you control, with quota for
  HPC instance families and permission to run Terraform against it.
- You want a **reproducible, version-controlled** cluster — image build,
  Terraform, Ansible config layer — rather than a hand-built one.
- You are comfortable with Terraform, Ansible, and a Slurm cluster; this is
  infrastructure tooling, not a hosted service.

It is probably **not** for you if you have an on-prem HPC allocation that
already runs CESM, or if you want a managed/turnkey CESM service — running this
means operating (and paying for) the underlying cloud resources yourself.

## Non-goals

- **Not a CESM distribution or a science tool.** It does not modify model
  physics, ship compsets, or validate results. CESM source, mods, and case
  configuration remain yours; `climorc` builds the machine CESM runs on and
  gets your work on and off it.
- **Not a general HPC scheduler or workflow engine.** It is CESM-shaped by
  design: PE-layout suggestions, case sync, and archive conventions all assume
  CESM/CIME.
- **Not multi-tenant.** One deployment is one team's fleet; there is no user
  isolation, quota, or accounting layer beyond Slurm's own.
- **Not a cost optimizer.** It emits what cost is built from (billing labels/tags,
  per-job records) but does not right-size, schedule, or bid for you.
- **Not a monitoring product.** See [Observability](#observability) below.
- **Not published to PyPI.** Install from a checkout; see below.

## Features

- **Multi-cloud HPC**: Run CESM on AWS ParallelCluster (hpc7a, EFA, FSx Lustre) or GCP Cluster Toolkit (h4d, Cloud RDMA, Managed Lustre)
- **Cluster lifecycle**: Deploy, monitor, and destroy HPC clusters with a single command
- **Workstation management**: Launch analysis workstations with bucket-mounted storage, VS Code integration, and file transfer
- **Image building**: Build cloud-optimized CESM images with Packer
- **Task configuration**: Get NTASKS recommendations for any compset and resolution
- **Secure access**: SSM (AWS) and IAP tunneling (GCP) for keyless SSH

## New here? Start with the quickstart

**[QUICKSTART.md](QUICKSTART.md) takes you from an empty clone to a running
fleet** — toolchain install, one-time cloud bootstrap, the three config files,
image builds, cluster deploys, and workstations, in order. It is the recommended
path for a first-time setup. The rest of this README is the reference: what the
CLI can do once you are up.

## ⚠️ This tool spends real money

`climorc` provisions production HPC infrastructure — hpc7a / h4d compute nodes,
FSx for Lustre and Managed Lustre filesystems, and persistent object storage. A
running cluster costs **on the order of dollars per node-hour**, and Lustre
filesystems bill continuously whether or not a job is running. It is entirely
possible to spend four figures in an afternoon.

Before you deploy anything:

- Set a **billing alert / budget** in the account you are deploying into.
- Start with a **dev alias** (ephemeral, small) rather than a prod one.
- Know how to stop everything — see [Tearing everything down](#tearing-everything-down).

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (recommended) or pip
- **AWS**: AWS CLI v2, SSM Session Manager Plugin, `aws-parallelcluster` CLI, Node.js (LTS)
- **GCP**: Google Cloud SDK (`gcloud`), Cluster Toolkit (`gcluster` ≥ 1.94.0), Terraform, Packer

Supported on Linux, macOS (Intel + Apple Silicon), and Windows **via WSL2**
(native Windows is not supported). After `uv sync`, run **`climorc doctor`** to
check your machine has everything (versions + auth) — and `climorc doctor --fix`
to install what's missing. See [aws/README.md](aws/README.md) and
[gcp/README.md](gcp/README.md) for platform-specific setup.

## Installation

```bash
uv tool install git+https://github.com/stardust-initiative/climorc.git
```

The wheel carries the Terraform roots, Ansible playbooks, Packer bakeries and node
scripts, so an installed `climorc` can deploy — no checkout required. Work on climorc
itself instead? `git clone … && cd climorc && uv sync`.

Verify installation:

```bash
climorc --help
```

## Configuration (from zero)

### Running jobs on clusters someone else built

Nothing to configure. Authenticate, ask the clouds what exists, and work:

```bash
climorc gcp login                    # or: aws sso login --profile <profile>
climorc init                         # creates ~/.config/climorc (found from any directory)
climorc clusters discover --save     # writes ~/.config/climorc/clusters.yaml
climorc clusters list
```

`discover` asks ParallelCluster and slurm-gcp what is running and writes a registry
to your user config directory, so `climorc` works from any directory with no repo,
no `.env`, and no Terraform anywhere near you.

### Running the infrastructure

One file. A cluster is a few lines; `climorc` derives the names, buckets, backend
keys, Terraform root, gcluster blueprint and Ansible inventory from them:

```yaml
# clusters.yaml
prefix: acme
gcp:
  project: acme-cloud
  default_cluster: <alias>
  clusters:
    <alias>:     {zone: <zone>, network: acme-vpc}
    <alias>-dev: {zone: <zone>, network: acme-vpc-dev}
```

That is the whole configuration: `climorc gcp cluster deploy <alias>-dev` renders the
deployment root into a cache directory and applies it. `climorc clusters show <alias>`
prints everything derived; `climorc clusters render <alias>` materialises the files
for review before anything runs.

**`prefix`** is the single most important value — it drives every `{prefix}-*` bucket
and resource name. Any derived value can be overridden per cluster, and an entry that
names its own `deployment_dir`/`ansible_inventory` is used exactly as written, so
hand-maintained roots keep working. Full details, including every variable and where
it belongs, are in [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

### Where that file lives

In `~/.config/climorc` (`climorc init` creates it) if it's just you, or in a **config
repository** if a team shares clusters: the same files plus a `pyproject.toml` that
pins climorc (`climorc init ./acme-climorc --repo`). See
[docs/config-repo.md](docs/config-repo.md).

## CLI Reference

Everything is the `climorc` CLI — day-to-day use *and* admin operations (image
builds, cluster lifecycle, deploy keys). Run `climorc --help` (and each sub-app's
`--help`) for the full list:

```
climorc
├── aws                                   # AWS ParallelCluster
│   ├── login                          # Authenticate via IAM Identity Center (SSO)
│   ├── cesm                              # day-to-day: on a running cluster
│   │   ├── ssh [COMMAND]             # Shell on the head node, or run COMMAND
│   │   ├── status                     # Cluster and job status
│   │   ├── suggest-tasks COMPSET RES  # NTASKS recommendations
│   │   ├── download PATH              # Download from head node
│   │   └── upload FILE                # Upload to head node
│   ├── cluster                           # admin: cluster lifecycle
│   │   ├── configure [ALIAS]          # Ansible config layer (over SSM)
│   │   ├── deploy [ALIAS]             # Terraform + Ansible bring-up
│   │   └── destroy [ALIAS]            # Destroy a dev cluster (prod: none)
│   ├── image                             # admin: CESM AMI
│   │   ├── build                      # Build the AMI with Packer
│   │   └── list                       # List available CESM AMIs
│   ├── deploy-key create --file KEY      # Store a GitHub deploy key (Secrets Manager)
│   └── ws
│       ├── launch [NAME]              # Create workstation
│       ├── list                       # List all workstations
│       ├── start / stop / destroy     # Lifecycle management
│       ├── ssh [NAME]                 # SSH into workstation
│       ├── code [NAME]                # Open VS Code remote
│       ├── upload / download          # File transfer
│       ├── mount / unmount [BUCKET]   # Mount/unmount an S3 bucket
│       ├── list-buckets               # List mountable buckets
│       └── setup-claude [NAME]        # Copy Claude credentials
├── gcp                                   # GCP Cluster Toolkit
│   ├── login                          # Authenticate with gcloud
│   ├── cesm                              # day-to-day: on a running cluster
│   │   ├── ssh [COMMAND]             # Shell on the controller, or run COMMAND
│   │   ├── status                     # Cluster status and jobs
│   │   ├── suggest-tasks COMPSET RES  # NTASKS recommendations
│   │   ├── download PATH              # Download from controller
│   │   └── upload FILE                # Upload to controller
│   ├── cluster                           # admin: cluster lifecycle
│   │   ├── configure [ALIAS]          # Ansible config layer (over IAP)
│   │   ├── create [ALIAS]             # gcluster generate from blueprint
│   │   ├── deploy [ALIAS]             # Terraform + gcluster + Ansible bring-up
│   │   └── destroy [ALIAS]            # Destroy cluster (prod needs confirm)
│   ├── image                             # admin: Slurm cluster image
│   │   ├── build [--zone] [--no-observability]  # Build with Packer
│   │   └── list                       # List available cluster images
│   ├── deploy-key create --file KEY      # Store a GitHub deploy key (Secret Manager)
│   └── ws
│       ├── launch [NAME]              # Create workstation
│       ├── list                       # List all workstations
│       ├── start / stop / destroy     # Lifecycle management
│       ├── ssh [NAME] [--controller]  # SSH (--controller: cluster via IAP)
│       ├── code [NAME] [--controller] # VS Code (--controller: cluster via IAP)
│       ├── upload / download [--controller]  # File transfer
│       ├── mount / unmount [BUCKET]   # Mount/unmount a GCS bucket
│       └── list-buckets               # List mountable buckets
├── bucket-sync                           # Cross-cloud/region data sync
│   ├── list                           # List configured sync jobs
│   └── run JOB                        # Trigger a sync job
├── tf                                    # admin: Terraform roots that are not clusters
│   ├── list                           # Roots, where their inputs and state live
│   ├── render ROOT                    # Render into the workspace, print the dir
    └── init / plan / apply / destroy ROOT [TF ARGS]  # e.g. `tf apply bucket-sync`
```

## Observability

climorc does **not** provide an end-to-end monitoring solution. What it does is make
sure every cluster emits the logs and metrics that cost, performance and error
monitoring are built from, into the cloud the cluster runs on, with the cluster's own
identity: Cloud Logging and Managed Service for Prometheus on GCP, CloudWatch Logs
and Amazon Managed Prometheus on AWS, plus each cloud's billing by the `cluster`
label/tag. There is nothing extra to run and no key to hand over. Build dashboards and
alerts on top with the cloud consoles or Grafana.

[docs/observability.md](docs/observability.md) lists everything emitted, its labels
and where it lands, with example queries and a Grafana outline. The ClickHouse-based
stack climorc shipped until v0.4.0 is preserved at
[v0.4.0/observability](https://github.com/stardust-initiative/climorc/tree/v0.4.0/observability).

## Quick Start

### AWS

```bash
# Connect to the cluster
climorc aws cesm ssh

# Check status
climorc aws cesm status

# Get task recommendations
climorc aws cesm suggest-tasks B1850 f19_g17

# Workstation workflow
climorc aws ws launch
climorc aws ws ssh
climorc aws ws code
climorc aws ws stop
```

### GCP

```bash
# Authenticate
climorc gcp login

# Connect to the cluster
climorc gcp cesm ssh

# Check cluster status
climorc gcp cesm status

# Get task recommendations
climorc gcp cesm suggest-tasks F2000climo f19_g17

# Workstation workflow
climorc gcp ws launch
climorc gcp ws ssh
climorc gcp ws code
climorc gcp ws stop
```

### Tearing everything down

Stopping spend, cheapest action first. `ws stop` and `ws destroy` are safe to run
any time; **cluster teardown is not** — read
[docs/cluster-teardown.md](docs/cluster-teardown.md) first, because unsynced case
output is lost with the filesystem.

```bash
# 1. Workstations — stop preserves the disk, destroy deletes it.
climorc aws ws stop  [NAME]        ;  climorc gcp ws stop  [NAME]
climorc aws ws destroy [NAME]      ;  climorc gcp ws destroy [NAME]

# 2. Clusters — run the teardown preflight first (active jobs? unsynced cases?).
climorc aws cluster destroy <alias>
climorc gcp cluster destroy <alias>
```

What keeps billing after a cluster is destroyed: the object-store buckets, the
Terraform state bucket, and any images you built. Those are cheap relative to
compute and Lustre, but they are not free — delete them explicitly when you are
done with a deployment.

## Project Structure

```
climorc/
├── climorc/                  # Python package (Typer CLI)
│   ├── app.py               # Root Typer app and sub-app wiring
│   ├── config.py            # Centralized settings, cluster configs, sync jobs
│   ├── aws/                 # AWS commands (cesm, images, ws)
│   ├── gcp/                 # GCP commands (auth, cesm, images, ws)
│   ├── sync.py, cost.py     # bucket-sync and cost sub-apps
│   ├── common/              # Shared logic (CESM PE recommendations)
│   └── utils/               # Helpers (auth, console, ssh, packer, etc.)
├── aws/, gcp/               # Per-cloud infra (mirror each other):
│   │                        #   ansible/  bakery/  cost-monitoring/  terraform/cesm-hpc/
├── shared/                  # Cloud-agnostic provisioning & telemetry:
│   │                        #   ansible/  bakery/  scripts/  cost-monitoring/  observability/
├── bucket-sync/             # Terraform for cross-cloud/region data sync jobs
├── observability/           # Grafana dashboards + GUIDE.md (querying the stack)
├── docs/                    # Runbooks (aws/gcp end-to-end tests)
├── tests/                   # pytest (tests/) + bats (tests/shell/)
└── pyproject.toml           # Package configuration
```

> **No deployment directories ship in this repo.** Every cluster's Terraform root
> and Ansible inventory is rendered from its entry in `clusters.yaml` into the
> workspace (`~/.cache/climorc/workspace`). `climorc clusters add -z <zone>` writes an
> entry from what the zone offers; `climorc clusters render <alias>` shows the result.

## Development

```bash
# Install in development mode
uv sync

# Run commands
climorc --help

# Run a specific command
climorc aws cesm status
```

### Adding a New Command

Each cloud provider's commands live in their own module under `climorc/aws/` or `climorc/gcp/`. Commands are Typer apps wired together in `climorc/app.py`.

```python
# Example: climorc/aws/cesm.py
import typer

app = typer.Typer(help="CESM model management (AWS)")


@app.command("my-command")
def my_command(
    arg: str = typer.Argument(..., help="Description"),
):
    """Command description shown in --help."""
    ...
```

## Documentation

- [QUICKSTART.md](QUICKSTART.md) - **Start here.** Empty clone → running fleet, end to end
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md) - Full configuration reference (every variable + where it belongs)
- [docs/cluster-teardown.md](docs/cluster-teardown.md) - Destroying a cluster safely, without losing work
- [docs/cesm-mods.md](docs/cesm-mods.md) - Optional: applying your own CESM source/case mods
- [aws/README.md](aws/README.md) - AWS setup, workflow, and reference
- [gcp/README.md](gcp/README.md) - GCP setup, workflow, and reference
- [aws/terraform/cesm-hpc/ARCHITECTURE.md](aws/terraform/cesm-hpc/ARCHITECTURE.md) - AWS infrastructure architecture
- [gcp/terraform/cesm-hpc/ARCHITECTURE.md](gcp/terraform/cesm-hpc/ARCHITECTURE.md) - GCP infrastructure architecture
- [shared/ansible/README.md](shared/ansible/README.md) - Ansible config-management layer (provisioning)
- [docs/observability.md](docs/observability.md) - What every cluster emits (logs, metrics, job records) and where
- [docs/cost.md](docs/cost.md) - How a job's and a cluster's cost is worked out, and the bill by cluster
- [AGENTS.md](AGENTS.md) - Guide for working on the repo (humans & AI assistants)
