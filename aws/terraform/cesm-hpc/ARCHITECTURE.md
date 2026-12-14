# AWS Infrastructure Documentation

This document describes the AWS infrastructure for running CESM workloads on AWS ParallelCluster, including architecture, Terraform configuration, and operational procedures.

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              AWS Cloud (<region>)                               │
├─────────────────────────────────────────────────────────────────────────────────┤
│                                                                                 │
│  ┌─────────────────────────────────────────────────────────────────────────┐   │
│  │                         VPC (10.0.0.0/16)                               │   │
│  │                                                                         │   │
│  │  ┌─────────────────────────────┐  ┌─────────────────────────────────┐  │   │
│  │  │   Public Subnet             │  │   Private Subnet                │  │   │
│  │  │   (10.0.1.0/24)             │  │   (10.0.10.0/24)                │  │   │
│  │  │                             │  │                                 │  │   │
│  │  │  ┌───────────────────────┐  │  │  ┌───────────────────────────┐ │  │   │
│  │  │  │     Head Node         │  │  │  │    Compute Nodes          │ │  │   │
│  │  │  │   (c5.2xlarge)        │  │  │  │  (<compute> x 0-50)       │ │  │   │
│  │  │  │                       │  │  │  │                           │ │  │   │
│  │  │  │  • Slurm Controller   │  │  │  │  • 1 MPI rank per core    │ │  │   │
│  │  │  │  • SSH (:22)          │──┼──┼──│  • EFA networking         │ │  │   │
│  │  │  │  • Elastic IP         │  │  │  │  • Placement Group        │ │  │   │
│  │  │  │                       │  │  │  │  • Auto-scaling (0→50)   │ │  │   │
│  │  │  └───────────────────────┘  │  │  └───────────────────────────┘ │  │   │
│  │  │           │                 │  │              │                 │  │   │
│  │  │           │                 │  │              │                 │  │   │
│  │  │  ┌────────▼────────┐        │  │              │                 │  │   │
│  │  │  │  NAT Gateway    │        │  │              │                 │  │   │
│  │  │  └────────┬────────┘        │  │              │                 │  │   │
│  │  └───────────┼─────────────────┘  └──────────────┼─────────────────┘  │   │
│  │              │                                   │                    │   │
│  │              ▼                                   ▼                    │   │
│  │  ┌───────────────────────────────────────────────────────────────┐   │   │
│  │  │                    FSx for Lustre (/shared)                    │   │   │
│  │  │                                                               │   │   │
│  │  │  • 1.2+ TB Storage (PERSISTENT_2)                              │   │   │
│  │  │  • LZ4 Compression                                            │   │   │
│  │  │  • Auto-import from S3                                        │   │   │
│  │  └───────────────────────────────────────────────────────────────┘   │   │
│  │                                   │                                   │   │
│  │  ┌────────────────────────────────┼───────────────────────────────┐  │   │
│  │  │          VPC Endpoints         │                               │  │   │
│  │  │  • S3 Gateway                  │                               │  │   │
│  │  │  • DynamoDB Gateway            │                               │  │   │
│  │  └────────────────────────────────┼───────────────────────────────┘  │   │
│  └───────────────────────────────────┼───────────────────────────────────┘   │
│                                      │                                       │
│  ┌───────────────────────────────────▼───────────────────────────────────┐   │
│  │                         S3 Bucket                                     │   │
│  │                    (acme-cesm-data)                               │   │
│  │                                                                       │   │
│  │  • /cesm-input - CESM input datasets (auto-imported to FSx)            │   │
│  │  • /output  - Archived model output (exported from FSx)               │   │
│  │  • /scripts - Initialization scripts                                  │   │
│  └───────────────────────────────────────────────────────────────────────┘   │
│                                                                               │
│  ┌───────────────────────────────────────────────────────────────────────┐   │
│  │                    Analysis Workstations                              │   │
│  │                                                                       │   │
│  │  • Separate EC2 instances (USERNAME-ws)                               │   │
│  │  • S3 access via IAM instance profile                                 │   │
│  │  • SSM Session Manager for keyless SSH                                │   │
│  └───────────────────────────────────────────────────────────────────────┘   │
│                                                                               │
│  ┌───────────────────────────────────────────────────────────────────────┐   │
│  │                    ParallelCluster API                                │   │
│  │                                                                       │   │
│  │  • CloudFormation-deployed Lambda functions                           │   │
│  │  • API Gateway for cluster management                                 │   │
│  │  • Used by Terraform provider                                         │   │
│  └───────────────────────────────────────────────────────────────────────┘   │
│                                                                               │
└───────────────────────────────────────────────────────────────────────────────┘
```

## Component Details

### Network Architecture

| Component | CIDR/Config | Purpose |
|-----------|-------------|---------|
| VPC | 10.0.0.0/16 | Primary network container |
| Public Subnet | 10.0.1.0/24 | Head node with internet access |
| Private Subnet | 10.0.10.0/24 | Compute nodes (no direct internet) |
| NAT Gateway | In public subnet | Outbound internet for private subnet |
| Internet Gateway | Attached to VPC | Inbound/outbound for public subnet |
| S3 VPC Endpoint | Gateway type | Direct S3 access (no NAT costs) |
| DynamoDB Endpoint | Gateway type | ParallelCluster state management |

### Security Groups

#### Head Node Security Group
| Direction | Protocol | Port | Source/Dest | Purpose |
|-----------|----------|------|-------------|---------|
| Ingress | All | All | Compute SG | Internal communication |
| Egress | All | All | 0.0.0.0/0 | Outbound traffic |

#### Compute Node Security Group
| Direction | Protocol | Port | Source/Dest | Purpose |
|-----------|----------|------|-------------|---------|
| Ingress | All | All | Self | EFA/MPI communication |
| Ingress | All | All | Head Node SG | Controller access |
| Egress | All | All | Self | EFA/MPI communication |
| Egress | All | All | 0.0.0.0/0 | Outbound traffic |

#### FSx Security Group
| Direction | Protocol | Port | Source/Dest | Purpose |
|-----------|----------|------|-------------|---------|
| Ingress | TCP | 988 | Head/Compute SG | Lustre metadata |
| Ingress | TCP | 1021-1023 | Head/Compute SG | Lustre data |
| Ingress | All | All | Self | Internal FSx |
| Egress | All | All | 0.0.0.0/0 | S3 data repository |

### IAM Configuration

#### Policies Created

1. **cesm-hpc-cesm-s3-access**
   - S3 ListBucket, GetBucketLocation on bucket
   - S3 GetObject, PutObject, DeleteObject on bucket/*

2. **cesm-hpc-fsx-management**
   - FSx Describe* (file systems, data repository tasks)
   - FSx CreateDataRepositoryTask (with project tag condition)

3. **cesm-hpc-head-node-additional**
   - CloudWatch Logs (create, write log streams)
   - EC2 Describe (instances, volumes)
   - SSM GetParameter (ParallelCluster settings)
   - Secrets Manager GetSecretValue (CESM deploy key)

#### Instance Profiles

| Profile | Attached Policies | Used By |
|---------|-------------------|---------|
| Head Node (auto) | S3, FSx, Head Node Additional, SSM | ParallelCluster head node |
| Compute Node (auto) | S3 | ParallelCluster compute nodes |
| ParallelClusterS3Access | cesm-s3-access, SSMManagedInstanceCore | Analysis workstations |

### Storage Configuration

#### FSx for Lustre
| Setting | Value | Notes |
|---------|-------|-------|
| Storage Capacity | 1200 GB | Minimum for Lustre |
| Deployment Type | PERSISTENT_2 | Durable, data persists after cluster deletion |
| Per-Unit Throughput | 250 MB/s/TiB | Configurable (125, 250, 500, 1000) |
| Compression | LZ4 | Reduces storage usage |
| Log Level | WARN_ERROR | CloudWatch logging for PERSISTENT_2 |

**Data Repository Associations (DRA)**

PERSISTENT_2 deployments use DRAs instead of legacy import_path/export_path:

| FSx Path | S3 Path | Auto-Import | Auto-Export |
|----------|---------|-------------|-------------|
| `/cesm-input` | `s3://acme-cesm-data/cesm-input` | NEW, CHANGED, DELETED | NEW, CHANGED, DELETED |
| `/output` | `s3://acme-cesm-data/output` | NEW, CHANGED, DELETED | NEW, CHANGED, DELETED |

DRAs provide bidirectional sync between specific FSx directories and S3 prefixes.

#### S3 Bucket
| Setting | Value |
|---------|-------|
| Bucket Name | acme-cesm-data |
| Versioning | Enabled |
| Encryption | AES256 (SSE-S3) |

### Compute Configuration

#### Head Node
| Setting | Value |
|---------|-------|
| Instance Type | c5.2xlarge |
| vCPUs | 8 |
| Memory | 16 GB |
| Root Volume | 100 GB gp3 |
| Elastic IP | Yes |

#### Compute Nodes

Three SLURM queues are configured in the cluster template. The queue set and each
queue's instance type are defined once in [`climorc/machines.py`](../../../climorc/machines.py)
(`AWS_QUEUES`, `AWS_FAMILIES`), with their core counts:

**`production` queue (default)**
| Setting | Value |
|---------|-------|
| Instance Type | the cluster entry's `compute:` (required, no default; rendered as `compute_instance_type`) |
| Physical Cores | per type, in `climorc/machines.py` (SMT disabled) |
| EFA | Enabled (100 Gbps) |
| Placement Group | Enabled |
| Min Count | 0 (configurable via `compute_min_count`) |
| Max Count | 50 (configurable via `compute_max_count`) |
| Root Volume | 50 GB gp3 |

**`hpc7a-48xl` queue**
| Setting | Value |
|---------|-------|
| Instance Type | hpc7a.48xlarge |
| Physical Cores | in `climorc/machines.py` (SMT disabled) |
| EFA | Enabled |
| Placement Group | Enabled |
| Min/Max Count | 0-50 |
| Root Volume | 50 GB gp3 |

**`hpc6a-48xl` queue**
| Setting | Value |
|---------|-------|
| Instance Type | hpc6a.48xlarge |
| Physical Cores | in `climorc/machines.py` (SMT disabled) |
| EFA | Enabled |
| Placement Group | Enabled |
| Min/Max Count | 0-50 |
| Root Volume | 50 GB gp3 |

## Terraform Configuration

### File Structure

```
aws/terraform/cesm-hpc/
├── deployment-main.tf        # Shared root wiring; climorc renders a root per cluster
├── modules/
│   ├── networking/           # VPC, subnets, NAT, endpoints
│   ├── security_groups/      # Security groups for head/compute/FSx
│   ├── iam/                  # IAM policies and roles
│   ├── storage/              # S3 bucket and configuration
│   ├── ssm/                  # SSM access
│   ├── slurm-accounting/     # Slurm accounting database
│   └── cluster/              # ParallelCluster (parallelcluster.tf), FSx with DRAs
│                             #   (fsx.tf), EC2 key pair (ec2.tf), GuardDuty
├── scripts/
│   └── submit_cesm.sh        # SLURM job submission script
├── configs/
│   ├── config_machines.xml   # CESM machine configuration
│   ├── config_compilers.xml  # CESM compiler configuration
│   └── config_batch.xml      # CESM batch configuration
├── templates/
│   └── cluster-config.yaml.tftpl  # ParallelCluster config template
├── extras/                   # Opt-in extra Terraform files (`extra_files:`)
└── README.md                  # Deployment guide
```

The per-cluster root (`terraform.tfvars`, `backend.tf`) is rendered from the cluster's
`clusters.yaml` entry into the climorc workspace; `climorc clusters render <alias>`
prints where.

**Note**: `fsx.tf` creates FSx for Lustre with Data Repository Associations (DRAs) when `manage_fsx_externally = true`. This allows FSx to persist across cluster recreations, preserving CESM installation and data.

### Key Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `aws_region` | derived from the entry's `zone` | AWS region (must offer the `compute:` type) |
| `cluster_name` | derived: `cesm-<code><zone-letter>-dev` / `-prod` | ParallelCluster name |
| `key_name` | derived: `{prefix}-cesm-parallelcluster` | EC2 key pair name |
| `compute_instance_type` | the entry's `compute:` (required) | Compute node instance type |
| `compute_max_count` | 50 | Maximum compute nodes |
| `fsx_storage_capacity` | 1200 | FSx storage in GB |
| `fsx_deployment_type` | PERSISTENT_2 | FSx deployment type (SCRATCH_2, PERSISTENT_2) |
| `fsx_per_unit_throughput` | 250 | Throughput per TiB (125, 250, 500, 1000) |
| `manage_fsx_externally` | false | Persist FSx across cluster updates (uses DRAs) |
| | | SSH ingress removed — all access via SSM |

### Provider Configuration

```hcl
# providers.tf
terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    aws-parallelcluster = {
      source  = "aws-tf/aws-parallelcluster"
      version = "~> 1.0"
    }
  }
}

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile
}

provider "aws-parallelcluster" {
  region   = var.aws_region
  profile  = var.aws_profile
  role_arn = var.pcluster_role_arn # arn:aws:iam::<ACCOUNT_ID>:role/PCAPIUserRole-...
}
```

## Prerequisites

### 1. AWS Account Setup

1. **Create IAM user** with programmatic access and permissions for:
   - EC2, VPC, IAM, S3, FSx, CloudWatch, Secrets Manager
   - CloudFormation (for ParallelCluster API)
   - Lambda, API Gateway (for ParallelCluster API)

2. **Configure AWS CLI**:
   ```bash
   aws configure --profile acme
   ```

### 2. Deploy ParallelCluster API

The ParallelCluster Terraform provider requires the ParallelCluster API to be deployed as a CloudFormation stack.

```bash
# Download the template
PCLUSTER_VERSION=3.14.1
curl -LO https://<region>-aws-parallelcluster.s3.<region>.amazonaws.com/parallelcluster/${PCLUSTER_VERSION}/api/parallelcluster-api.yaml

# Deploy the stack
aws cloudformation create-stack \
  --stack-name ParallelClusterApi \
  --template-body file://parallelcluster-api.yaml \
  --capabilities CAPABILITY_NAMED_IAM CAPABILITY_AUTO_EXPAND \
  --region <region> \
  --profile acme

# Wait for completion
aws cloudformation wait stack-create-complete \
  --stack-name ParallelClusterApi \
  --region <region> \
  --profile acme

# Get the API role ARN (needed for providers.tf)
aws cloudformation describe-stacks \
  --stack-name ParallelClusterApi \
  --query 'Stacks[0].Outputs[?OutputKey==`ParallelClusterApiUserRole`].OutputValue' \
  --output text \
  --region <region> \
  --profile acme
```

### 3. Create SSH Key Pair

```bash
# Generate key pair
ssh-keygen -t rsa -b 4096 -f ~/.ssh/acme-cesm-parallelcluster -N ""

# Import to AWS
aws ec2 import-key-pair \
  --key-name acme-cesm-parallelcluster \
  --public-key-material fileb://~/.ssh/acme-cesm-parallelcluster.pub \
  --region <region> \
  --profile acme
```

### 4. Create CESM Deploy Key (Optional)

If using private CESM modifications repository:

```bash
# Store deploy key in Secrets Manager
aws secretsmanager create-secret \
  --name cesm-github-deploy-key \
  --secret-string "$(cat ~/.ssh/cesm-deploy-key)" \
  --region <region> \
  --profile acme
```

## Deployment

### Initial Deployment

Clusters are entries in `clusters.yaml`; climorc renders each one's Terraform root
(there is no committed per-cluster directory and no tfvars file to write by hand).
Overrides go in the entry's `tfvars:`.

```bash
# Add an entry for the availability zone (AWS entries must set `compute:`)
climorc clusters add <alias> -z <availability-zone> --cloud aws --write

# Review the rendered root
climorc clusters render <alias>

# Deploy: Terraform (prod reviews the plan interactively), then Ansible
climorc aws cluster deploy <alias>
```

SSH ingress is removed — all access is via SSM (no inbound ports needed).

### Deployment Timeline

| Phase | Duration | Description |
|-------|----------|-------------|
| VPC/Networking | ~2 min | VPC, subnets, NAT, endpoints |
| IAM/S3 | ~1 min | Policies, roles, bucket |
| FSx | ~10 min | File system creation |
| ParallelCluster | ~20-30 min | Head node, Slurm, bootstrap |
| **Total** | ~35-45 min | Full deployment |

### Verify Deployment

```bash
# Verify cluster status
pcluster describe-cluster \
  --cluster-name <cluster> \
  --region <region>

# Get head node IP
aws ec2 describe-instances \
  --filters "Name=tag:parallelcluster:cluster-name,Values=<cluster>" \
            "Name=tag:parallelcluster:node-type,Values=HeadNode" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' \
  --output text \
  --region <region> \
  --profile acme
```

## Modifying the Infrastructure

### Updating Cluster Configuration

Some changes require cluster recreation:

| Change Type | Action Required |
|-------------|-----------------|
| Instance types | Cluster update |
| Max node count | Cluster update |
| Security groups | Cluster update |
| FSx settings | Cluster recreation |
| Custom AMI | Cluster update |
| Bootstrap scripts | Cluster recreation |

```bash
# Edit the cluster's entry (or its `tfvars:`) in clusters.yaml, then:
climorc clusters render <alias>     # review
climorc aws cluster deploy <alias>  # plan + apply, then Ansible
```

### Scaling Compute Nodes

Compute nodes scale automatically based on SLURM queue:

```bash
# On head node: Submit job requesting nodes
./case.submit                     # from the case directory

# Watch nodes scale up
watch sinfo -N -l

# Cancel job to scale down
scancel <job_id>
```

### Changing FSx Storage

FSx capacity can only be increased, not decreased:

```bash
# In the cluster's clusters.yaml entry, under tfvars:
#   fsx_storage_capacity: 2400  # Must be multiple of 1200
climorc aws cluster deploy <alias>
```

### Managing FSx Externally

To persist FSx across cluster updates:

```bash
# In the cluster's clusters.yaml entry, under tfvars:
#   manage_fsx_externally: true
climorc aws cluster deploy <alias>

# FSx will persist even if cluster is destroyed
```

## ParallelCluster UI (Optional)

A web-based management UI can be deployed alongside the cluster. It is disabled by default.

| Variable | Default | Description |
|----------|---------|-------------|
| `deploy_pcluster_ui` | `false` | Deploy the ParallelCluster UI CloudFormation stack |
| `pcluster_ui_stack_name` | `ParallelClusterUI` | CloudFormation stack name for the UI |
| `pcluster_ui_admin_email` | `""` | Admin email for Cognito authentication (required when deploying) |

To enable, set `deploy_pcluster_ui = true` and provide `pcluster_ui_admin_email` in the cluster entry's `tfvars:`. The UI URL will be available in the Terraform output `pcluster_ui_url`.

## Destroying Infrastructure

### Full Teardown

```bash
# Dev clusters only: detaches the data bucket first. Prod has no destroy path.
climorc aws cluster destroy <alias>
```

**Warning**: This deletes:
- ParallelCluster (head node, compute nodes)
- FSx for Lustre (unless managed externally)
- VPC and networking
- Security groups
- IAM policies

**Preserved**:
- S3 bucket (must delete manually if needed)
- Secrets Manager secrets
- ParallelCluster API stack

### Partial Teardown

Run these in the rendered root (`climorc clusters render <alias>` prints its path):

```bash
# Destroy only the cluster (keep networking, storage)
terraform destroy -target=module.pcluster

# Destroy FSx only
terraform destroy -target=aws_fsx_lustre_file_system.cesm
```

### Cleanup ParallelCluster API

```bash
aws cloudformation delete-stack \
  --stack-name ParallelClusterApi \
  --region <region> \
  --profile acme
```

### Delete S3 Bucket

```bash
# Empty the bucket first
aws s3 rm s3://{prefix}-model-data-<code> --recursive --profile acme

# Delete the bucket
aws s3 rb s3://{prefix}-model-data-<code> --profile acme
```

## Cost Optimization

### Current Architecture Costs (Estimates)

Example on-demand prices for one region; prices vary by region.

| Component | Instance/Type | Hourly | Monthly (24/7) |
|-----------|---------------|--------|----------------|
| Head Node | c5.2xlarge | $0.34 | ~$245 |
| Compute (per node) | hpc7a.96xlarge | $5.76 | ~$4,147 |
| FSx (1.2 TB PERSISTENT_2) | - | $0.19 | ~$137 |
| NAT Gateway | - | $0.045 + data | ~$32 + data |
| EBS (head node) | 100 GB gp3 | $0.01 | ~$8 |

### Cost-Saving Strategies

1. **Scale to zero**: `compute_min_count = 0` stops compute billing when idle

2. **Stop cluster when not in use**:
   ```bash
   # Stop cluster (keeps FSx)
   pcluster update-compute-fleet \
     --cluster-name <cluster> \
     --status STOP_REQUESTED \
     --region <region>
   ```

3. **Use Spot instances** (if supported by workload):
   ```yaml
   # In cluster config
   CapacityType: SPOT
   ```

4. **Right-size head node**: c5.2xlarge is sufficient for most workloads

5. **Manage FSx externally**: Avoid recreating 10+ minutes of FSx setup

## Monitoring and Logging

### CloudWatch Logs

Log groups created:
- `/aws/parallelcluster/<cluster>` - Cluster logs
- `/aws/parallelcluster/<cluster>/cfn-init` - Bootstrap logs
- `/aws/parallelcluster/<cluster>/supervisord` - Service logs
- `/aws/parallelcluster/<cluster>/slurmctld` - Slurm controller

### CloudWatch Dashboards

ParallelCluster creates dashboards for:
- Cluster status
- Node utilization
- Storage metrics

### Useful Commands

```bash
# View cluster events
pcluster describe-cluster \
  --cluster-name <cluster> \
  --region <region> \
  --query 'clusterStatus'

# View compute fleet status
pcluster describe-compute-fleet \
  --cluster-name <cluster> \
  --region <region>

# View CloudWatch logs
aws logs tail /aws/parallelcluster/<cluster> \
  --follow \
  --region <region> \
  --profile acme
```

## Troubleshooting

### Cluster Creation Failed

```bash
# Check CloudFormation events
aws cloudformation describe-stack-events \
  --stack-name <cluster> \
  --region <region> \
  --profile acme \
  --query 'StackEvents[?ResourceStatus==`CREATE_FAILED`]'

# Check bootstrap logs
aws logs get-log-events \
  --log-group-name /aws/parallelcluster/<cluster>/cfn-init \
  --log-stream-name $(aws logs describe-log-streams \
    --log-group-name /aws/parallelcluster/<cluster>/cfn-init \
    --order-by LastEventTime \
    --descending \
    --query 'logStreams[0].logStreamName' \
    --output text) \
  --region <region> \
  --profile acme
```

### Compute Nodes Not Starting

```bash
# Check Slurm controller logs (on head node)
sudo tail -f /var/log/slurmctld.log

# Check node reasons
sinfo -R

# Resume nodes
sudo scontrol update nodename=queue-st-hpc6a-[1-10] state=resume
```

### FSx Issues

```bash
# Check FSx status
aws fsx describe-file-systems \
  --region <region> \
  --profile acme

# Check data repository tasks
aws fsx describe-data-repository-tasks \
  --region <region> \
  --profile acme
```

### SSM Connection Failed

```bash
# Check SSM agent status (on instance via SSH key)
sudo systemctl status snap.amazon-ssm-agent.amazon-ssm-agent

# Restart SSM agent
sudo systemctl restart snap.amazon-ssm-agent.amazon-ssm-agent

# Verify IAM role has SSM policy
aws iam list-attached-role-policies \
  --role-name <instance-role-name> \
  --profile acme
```

## References

- [AWS ParallelCluster Documentation](https://docs.aws.amazon.com/parallelcluster/)
- [ParallelCluster Terraform Provider](https://registry.terraform.io/providers/aws-tf/aws-parallelcluster/latest)
- [FSx for Lustre Documentation](https://docs.aws.amazon.com/fsx/latest/LustreGuide/)
- [EFA Documentation](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/efa.html)
- [CESM Documentation](https://escomp.github.io/CESM/)
