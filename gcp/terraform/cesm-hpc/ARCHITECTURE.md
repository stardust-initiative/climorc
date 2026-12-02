# CESM HPC Infrastructure on GCP

Detailed architecture documentation for CESM HPC deployment on Google Cloud Platform using Cluster Toolkit.

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              GCP Project                                     │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                      cesm-vpc-euw4 (10.0.0.0/16)                     │   │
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
│  │  │  acme-model-data-euw4     │  │  acme-model-scratch-euw4      │ │ │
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
| VPC Name | `cesm-vpc-euw4` |
| CIDR Range | `10.0.0.0/16` |
| Region | `europe-west4` |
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

| Role | Machine Type | vCPUs | Memory | Network |
|------|--------------|-------|--------|---------|
| Controller | `c3-standard-8` | 8 | 32 GB | Standard |
| Compute (h4d) | `h4d-standard-192` | 192 | 720 GB | Cloud RDMA |
| Compute (h3) | `h3-standard-88` | 88 | 352 GB | 200 Gbps |
| Compute (c2d) | `c2d-highcpu-112` | 112 | 224 GB | 100 Gbps (Tier1) |

### Compute Instance Details

Three compute partitions are available. H4D is the default; H3 and C2D are fallbacks.

**H4D (default partition)**

| Feature | Specification |
|---------|---------------|
| CPU | AMD EPYC Turin (Zen 5) |
| Cores | 192 single-threaded vCPUs |
| Memory | 720 GB DDR5 |
| Network | 200 Gbps Cloud RDMA |
| Disk Type | hyperdisk-balanced |

**H3 (fallback partition)**

| Feature | Specification |
|---------|---------------|
| CPU | Intel Sapphire Rapids (4th Gen Xeon) |
| Cores | 88 single-threaded vCPUs |
| Memory | 352 GB DDR5 |
| Network | 200 Gbps gVNIC |
| Disk Type | pd-balanced |

**C2D (wide-availability fallback)**

| Feature | Specification |
|---------|---------------|
| CPU | AMD EPYC Milan (3rd Gen) |
| Cores | 112 vCPUs (SMT) |
| Memory | 224 GB DDR4 |
| Network | 100 Gbps (Tier1 enabled) |
| Disk Type | pd-ssd |

> **Note:** H4D and H3 instances have limited availability and may experience capacity constraints. C2D is available in 24+ regions and serves as the most reliable fallback. Submit to fallback partitions with: `sbatch -p h3 job.sh` or `sbatch -p c2d job.sh`.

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

**acme-model-data-euw4** (Standard class):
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

**acme-model-scratch-euw4** (Standard class, 30-day lifecycle):
```
└── staging/             # Temporary staging area
```

### Data Transfer

| Direction | Command | Description |
|-----------|---------|-------------|
| GCS → Lustre | `sync-input` | Sync input data |
| Lustre → GCS | `sync-cesm-data` | Archive output |

## Controller Initialization

When the cluster controller boots, it runs `/opt/cesm/setup/init_cesm.sh` as a startup script. This is the only script baked into the image — all other scripts are downloaded from GCS at init time, allowing updates without image rebuilds.

The init script performs:

1. **Wait for shared storage** — polls until `/shared` (Managed Lustre) is mounted
2. **Download scripts from GCS** — fetches all helper scripts from `gs://acme-model-data-euw4/scripts`
3. **Install CESM 2.1.5** — clones from Git to `/shared/cesm/CESM2.1.5/` (skipped if already present)
4. **Create symlinks** — installs helper commands (`sync-input`, `sync-cesm-data`, `apply-cesm-mods`, `view-sync-logs`) to `/usr/local/bin/`
5. **Configure ~/.cime/** — sets up CESM machine, compiler, and batch configs for all users
6. **Set permissions** — runs `chmod -R a+rwX` on shared directories so all users can create cases and write data

The script is idempotent: re-running re-downloads scripts (picking up updates) without re-cloning CESM if it's already installed. Logs are written to `/var/log/cesm-init.log`.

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

**cesm-euw4b@PROJECT_ID.iam.gserviceaccount.com**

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
  region: europe-west4
  zone: europe-west4-b
  h4d_machine_type: h4d-standard-192
  h3_machine_type: h3-standard-88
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

      # H4D partition (default) — 192 single-threaded cores, Cloud RDMA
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

      # H3 partition (fallback) — 88 single-threaded cores, 200 Gbps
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

      # C2D partition (wide-availability fallback) — 112 vCPUs, 24+ regions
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

### Compute Costs (europe-west4)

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

1. Redeploy infrastructure: `terraform apply`
2. Rebuild cluster: `cd gcp/terraform/cesm-hpc && FORCE=true ./deploy.sh create && ./deploy.sh deploy`
3. Restore data: `sync-input`
4. Recreate cases from archived data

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
