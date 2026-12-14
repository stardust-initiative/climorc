# CESM HPC Infrastructure on GCP

Detailed architecture documentation for CESM HPC deployment on Google Cloud Platform using Cluster Toolkit.

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              GCP Project                                     │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                     cesm-vpc-<code> (10.0.0.0/16)                    │   │
│  │                                                                      │   │
│  │  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐   │   │
│  │  │ Controller       │  │  Compute Subnet  │  │  Storage Subnet  │   │   │
│  │  │   10.0.1.0/24    │  │   10.0.2.0/24    │  │   10.0.3.0/24    │   │   │
│  │  │                  │  │                  │  │                  │   │   │
│  │  │  ┌────────────┐  │  │  ┌────────────┐  │  │  ┌────────────┐  │   │   │
│  │  │  │  Slurm     │  │  │  │   h4d-     │  │  │  │  Managed   │  │   │   │
│  │  │  │ Controller │  │  │  │standard-192│  │  │  │  Lustre    │  │   │   │
│  │  │  │ c3-std-8   │  │  │  │  (0-50)    │  │  │  │   9 TB     │  │   │   │
│  │  │  └────────────┘  │  │  └────────────┘  │  │  └────────────┘  │   │   │
│  │  └──────────────────┘  └──────────────────┘  └──────────────────┘   │   │
│  │                              │                        │              │   │
│  │                              │   Cloud RDMA           │              │   │
│  │                              └────────────────────────┘              │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                      │                                      │
│                               Cloud NAT                                     │
│                                      │                                      │
│  ┌───────────────────────────────────┴───────────────────────────────────┐ │
│  │                          Cloud Storage (GCS)                           │ │
│  │  ┌─────────────────────────────┐  ┌─────────────────────────────────┐ │ │
│  │  │ {prefix}-model-data-<code>  │  │ {prefix}-model-scratch-<code>   │ │ │
│  │  │  - input/                   │  │  - Temporary staging            │ │ │
│  │  │  - output/runs/             │  │  - 30-day lifecycle             │ │ │
│  │  └─────────────────────────────┘  └─────────────────────────────────┘ │ │
│  └───────────────────────────────────────────────────────────────────────┘ │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                         Identity-Aware Proxy (IAP)                   │   │
│  │                         Secure SSH Access (35.235.240.0/20)          │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

## Network Configuration

### VPC Network

| Resource | Value |
|----------|-------|
| VPC Name | `cesm-vpc-<code>` |
| CIDR Range | `10.0.0.0/16` |
| Region | `<region>` |
| Routing Mode | Regional |

### Subnets

| Subnet | CIDR | Purpose |
|--------|------|---------|
| `cesm-subnet-controller` | `10.0.1.0/24` | Controller node |
| `cesm-subnet-compute` | `10.0.2.0/24` | Compute nodes (private) |
| `cesm-subnet-storage` | `10.0.3.0/24` | Managed Lustre / storage |

### Firewall Rules

| Rule | Direction | Source/Dest | Ports | Purpose |
|------|-----------|-------------|-------|---------|
| `allow-iap-ssh` | Ingress | `35.235.240.0/20` | TCP 22 | IAP SSH tunneling |
| `allow-internal` | Ingress | `10.0.0.0/16` | TCP/UDP/ICMP all | Internal cluster communication |
| `allow-slurm` | Ingress | `10.0.0.0/16` | TCP 6817-6819 | Slurm scheduler/daemon |
| `allow-slurmctld` | Ingress | `10.0.0.0/16` | TCP 6820-6830 | Slurmctld communication |
| `allow-mpi` | Ingress | `10.0.0.0/16` | TCP/UDP 1024-65535 | MPI traffic |
| `allow-lustre` | Ingress | `10.0.0.0/16` | TCP 988, 1021-1023 | Managed Lustre |
| `allow-nfs` | Ingress | `10.0.0.0/16` | TCP/UDP 111, 2049, 20048 | NFS (Slurm controller) |
| `allow-health-checks` | Ingress | `35.191.0.0/16`, `130.211.0.0/22` | TCP all | GCP health checks |
| `allow-egress` | Egress | `0.0.0.0/0` | All | Outbound traffic |

### Private Service Connection

A VPC peering connection to `servicenetworking.googleapis.com` is established for managed storage services (Managed Lustre). This creates a reserved IP range within the VPC for private connectivity to Google-managed services, avoiding public internet traversal.

### Cloud NAT

Provides outbound internet access for compute nodes (no public IPs):

```
Cloud Router: cesm-router
Cloud NAT: cesm-nat
NAT IPs: Auto-allocated
Source Subnet IP Ranges: All subnets
```

## Compute Configuration

### Instance Types

| Role | Machine Type | Network |
|------|--------------|---------|
| Controller | `c3-standard-8` | Standard |
| Compute (h4d) | see `climorc/machines.py` | Cloud RDMA |
| Compute (h3) | see `climorc/machines.py` | 200 Gbps |
| Compute (c2d) | see `climorc/machines.py` | 100 Gbps (Tier1) |

The machine type, core count (one MPI rank per physical core) and build flags of each
compute family are defined once, in [`climorc/machines.py`](../../../climorc/machines.py);
this page does not restate them.

### Compute Instance Details

Three compute partitions are available. H4D is the default; H3 and C2D are fallbacks.

**H4D (default partition)**

| Feature | Specification |
|---------|---------------|
| CPU | AMD EPYC Turin (Zen 5) |
| Memory | 720 GB DDR5 |
| Network | 200 Gbps Cloud RDMA |
| Disk Type | hyperdisk-balanced |

**H3 (fallback partition)**

| Feature | Specification |
|---------|---------------|
| CPU | Intel Sapphire Rapids (4th Gen Xeon) |
| Memory | 352 GB DDR5 |
| Network | 200 Gbps gVNIC |
| Disk Type | pd-balanced |

**C2D (wide-availability fallback)**

| Feature | Specification |
|---------|---------------|
| CPU | AMD EPYC Milan (3rd Gen) |
| SMT | On (vCPUs = 2x cores) |
| Memory | 224 GB DDR4 |
| Network | 100 Gbps (Tier1 enabled) |
| Disk Type | pd-ssd |

> **Note:** H4D and H3 instances have limited availability and may experience capacity constraints; C2D is the most widely offered and serves as the most reliable fallback. Zones differ in which families they offer, and offerings change: check with `climorc gcp partitions list -z <zone>`. Submit to fallback partitions with: `sbatch -p h3 job.sh` or `sbatch -p c2d job.sh`.

### Auto-Scaling Configuration

```yaml
Partition: h4d (default)
Min Nodes: 0
Max Nodes: 50

Partition: h3 (fallback)
Min Nodes: 0
Max Nodes: 20

Partition: c2d (wide-availability fallback)
Min Nodes: 0
Max Nodes: 20

Idle Timeout: 300 seconds (5 minutes)
Scaling Mode: On-demand (suspend/resume)
```

Nodes automatically:
- Scale up when jobs are submitted to the queue
- Scale down after 5 minutes of idle time
- Support preemptible/spot instances for cost savings

## Storage Configuration

### Managed Lustre (DDN EXAScaler)

High-performance Lustre storage for active workloads (GA July 2025):

| Setting | Value |
|---------|-------|
| Name | `cesm-lustre` |
| Capacity | 9,000 GiB (9 TB) |
| Mount Point | `/shared` |
| Throughput Tier | 1000 MB/s per TiB |
| Performance | ~9 GB/s throughput, <1 ms latency |
| Protocol | Lustre (POSIX-compatible) |
| Access | All cluster nodes via Lustre client |

Directory structure:
```
/shared/cesm/
├── CESM2.1.5/           # CESM installation
├── cases/               # Active case directories
├── inputdata/           # Input data (synced from GCS)
├── scripts/             # Helper scripts
├── baseline/            # Baseline data
└── tmp/                 # Temporary files
```

### GCS Buckets

Long-term storage and data transfer:

**{prefix}-model-data-\<code\>** (Standard class):
```
├── input/               # CESM input datasets
│   └── cesm_inputdata/  # Mirrored from NCAR
└── output/
    └── runs/            # Archived model output
        └── CASE_NAME/
            ├── metadata.json
            ├── timing/
            ├── logs/
            └── history/
```

**{prefix}-model-scratch-\<code\>** (Standard class, 30-day lifecycle):
```
└── staging/             # Temporary staging area
```

### Data Transfer

| Direction | Command | Description |
|-----------|---------|-------------|
| GCS → Lustre | `sync-input` | Sync input data |
| Lustre → GCS | `sync-cesm-data` | Archive output |

## Controller Initialization

When the cluster controller boots, it runs `/opt/cesm/setup/init_cesm.sh` as a startup script. It is a pure stub: it waits for `/shared` (Managed Lustre) to mount, creates `/shared/cesm`, installs CESM 2.1.5 (skipped if already present), and stops. Logs are written to `/var/log/cesm-init.log`.

**Ansible installs everything else** — helper scripts and commands (`sync-input`, `sync-cesm-data`, `apply-cesm-mods`, `view-sync-logs`), the CIME machine/compiler/batch configs, permissions on the shared tree. It runs as part of `climorc gcp cluster deploy <alias>`, and a controller rebuild must be followed by `climorc gcp cluster configure <alias>`. See [shared/ansible/README.md](../../../shared/ansible/README.md).

## Software Stack

### CESM Image Components

Base: `slurm-gcp-6-11-hpc-rocky-linux-8` (from `schedmd-slurm-public` project)

| Component | Version | Location |
|-----------|---------|----------|
| Rocky Linux | 8.x | Base OS |
| Slurm | 6.11 (SchedMD GCP) | System package |
| OpenMPI | 4.1.x | System package |
| GCC | 12.x | System package |
| HDF5 | 1.14.x | `/opt/cesm/hdf5/` |
| NetCDF-C | 4.9.x | `/opt/cesm/netcdf/` |
| NetCDF-Fortran | 4.6.x | `/opt/cesm/netcdf/` |
| PnetCDF | 1.12.x | `/opt/cesm/pnetcdf/` |
| CESM | 2.1.5 | `/shared/cesm/CESM2.1.5/` |

### Compiler Optimization

Built `-march=znver3` for cross-cloud FP reproducibility (AWS parity, issue #91).
h4d is AMD Turin (Zen 5) but runs the znver3 binary fine (backward-compatible,
AVX-512 off — matching AWS's vector width):

```
CFLAGS:  -march=znver3 -mtune=znver3
FFLAGS:  -march=znver3 -mtune=znver3
```

## IAM Configuration

### Service Account

**\<cluster\>@\<project\>.iam.gserviceaccount.com** (named after the cluster)

Required roles:

| Role | Purpose |
|------|---------|
| `roles/compute.instanceAdmin.v1` | Manage compute instances |
| `roles/iam.serviceAccountUser` | Use service account |
| `roles/storage.objectAdmin` | Access GCS buckets |
| `roles/lustre.admin` | Manage Managed Lustre |
| `roles/secretmanager.secretAccessor` | Access secrets |
| `roles/logging.logWriter` | Write to Cloud Logging |
| `roles/monitoring.metricWriter` | Write to Cloud Monitoring |

### User Permissions

Users need:
- `roles/iap.tunnelResourceAccessor` - IAP tunnel access
- `roles/compute.osLogin` or SSH key in instance metadata

## Cluster Toolkit Blueprint

The cluster is defined by a blueprint rendered from `gcp/terraform/cesm-hpc/blueprints/multi.yaml`
or `h4d.yaml` (shown here in simplified form):

```yaml
blueprint_name: cesm-slurm

vars:
  project_id: (required)
  deployment_name: cesm-cluster
  region: <region>
  zone: <zone>
  h4d_machine_type: ...       # from climorc/machines.py
  h3_machine_type: ...
  lustre_size_gib: 9000       # 9 TB minimum at 1000 tier
  lustre_throughput_tier: 1000  # MB/s per TiB

deployment_groups:
  - group: primary
    modules:
      - id: network
        source: modules/network/pre-existing-vpc

      - id: homefs
        source: modules/file-system/managed-lustre
        use: [network]

      # H4D partition (default) — Cloud RDMA
      - id: h4d_nodeset
        source: community/modules/compute/schedmd-slurm-gcp-v6-nodeset
        use: [network]
        settings:
          machine_type: $(vars.h4d_machine_type)
          node_count_dynamic_max: 50

      - id: h4d_partition
        source: community/modules/compute/schedmd-slurm-gcp-v6-partition
        use: [h4d_nodeset]
        settings:
          partition_name: h4d
          is_default: true

      # H3 partition (fallback) — 200 Gbps
      - id: h3_nodeset
        source: community/modules/compute/schedmd-slurm-gcp-v6-nodeset
        use: [network]
        settings:
          machine_type: $(vars.h3_machine_type)
          node_count_dynamic_max: 20

      - id: h3_partition
        source: community/modules/compute/schedmd-slurm-gcp-v6-partition
        use: [h3_nodeset]
        settings:
          partition_name: h3

      # C2D partition (wide-availability fallback)
      - id: c2d_nodeset
        source: community/modules/compute/schedmd-slurm-gcp-v6-nodeset
        use: [network]
        settings:
          machine_type: $(vars.c2d_machine_type)
          node_count_dynamic_max: 20

      - id: c2d_partition
        source: community/modules/compute/schedmd-slurm-gcp-v6-partition
        use: [c2d_nodeset]
        settings:
          partition_name: c2d

      - id: slurm_controller
        source: community/modules/scheduler/schedmd-slurm-gcp-v6-controller
        use: [network, homefs, h4d_partition, h3_partition, c2d_partition]
```

## Monitoring and Logging

### Cloud Ops Agent

Installed on all nodes for:
- System metrics (CPU, memory, disk, network)
- Slurm log collection
- Custom CESM metrics

### Log Locations

| Log | Cloud Logging Filter |
|-----|---------------------|
| Slurm Controller | `resource.labels.instance_id="controller" AND "slurmctld"` |
| Slurm Daemon | `jsonPayload.ident="slurmd"` |
| CESM Build | Case directory: `bld/*.log` |
| CESM Run | Case directory: `run/*.log` |

### Monitoring Dashboards

Create custom dashboards for:
- Cluster utilization (nodes active vs. idle)
- Job queue depth
- Storage usage
- Network throughput

## Cost Estimation

### Compute Costs (example; prices vary by region)

| Resource | On-Demand ($/hr) | Spot ($/hr) |
|----------|-----------------|-------------|
| h4d-standard-192 | ~$8.50 | ~$2.55 |
| h3-standard-88 | ~$5.17 | ~$1.55 |
| c2d-highcpu-112 | ~$3.50 | ~$1.05 |
| c3-standard-8 (controller) | ~$0.40 | N/A |

### Storage Costs

| Resource | Monthly Cost |
|----------|--------------|
| Managed Lustre 9TB | ~$1,700 |
| GCS Standard (1TB) | ~$20 |
| Egress (1TB) | ~$80 |

### Example Monthly Costs

**Development (minimal usage)**:
- Controller running 24/7: ~$144
- 10 hours compute (4 nodes): ~$340
- Managed Lustre 9TB: ~$1,700
- **Total: ~$2,200/month**

**Production (heavy usage)**:
- Controller running 24/7: ~$144
- 500 hours compute (8 nodes avg): ~$34,000
- Managed Lustre 9TB: ~$1,700
- GCS storage (5TB): ~$100
- **Total: ~$36,200/month**

### Cost Optimization Tips

1. **Use Spot instances** for fault-tolerant workloads (70% savings)
2. **Scale to zero** when not running jobs
3. **Right-size** using `suggest-tasks` recommendations
4. **Clean up** scratch data with lifecycle policies
5. **Committed use discounts** for predictable workloads

## Security Best Practices

1. **No public IPs** - All access via IAP tunneling
2. **VPC Service Controls** - Consider perimeter for sensitive data
3. **Customer-managed encryption keys** - For Managed Lustre and GCS
4. **Audit logging** - Enable Data Access logs
5. **Secret Manager** - Store GitHub tokens and credentials

## Disaster Recovery

### Backup Strategy

| Data | Backup Method | Frequency |
|------|--------------|-----------|
| CESM cases | GCS sync | After each run |
| Input data | GCS archive | Weekly |
| Configuration | Git repository | On change |

### Recovery Procedure

1. Redeploy infrastructure and rebuild the cluster: `climorc gcp cluster deploy <alias>` (base Terraform, then gcluster, then Ansible)
2. Restore data: `sync-input`
3. Recreate cases from archived data

## Comparison with AWS

| Feature | AWS | GCP |
|---------|-----|-----|
| **Orchestration** | ParallelCluster | Cluster Toolkit |
| **Scheduler** | Slurm | Slurm (SchedMD) |
| **Compute** | hpc7a.96xlarge (192 cores) | h4d / h3 / c2d (multi-partition) |
| **Network** | 100 Gbps EFA | 200 Gbps Cloud RDMA |
| **Storage** | FSx for Lustre | Managed Lustre (DDN EXAScaler) |
| **Object** | S3 | GCS |
| **Access** | SSM Session Manager | IAP Tunneling |
| **Cost** | Comparable | Comparable |

Both platforms provide similar capabilities with slight differences in implementation details.
