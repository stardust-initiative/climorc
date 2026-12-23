# CESM on AWS ParallelCluster

This configuration deploys a cost-optimized, multi-node HPC environment for running the Community Earth System Model (CESM) on AWS ParallelCluster.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                                    VPC                                       │
│  ┌─────────────────────────────┐    ┌─────────────────────────────────────┐ │
│  │      Public Subnet          │    │         Private Subnet               │ │
│  │  ┌───────────────────────┐  │    │  ┌─────────────────────────────────┐│ │
│  │  │     Head Node         │  │    │  │      Compute Nodes (0-50)       ││ │
│  │  │   c5.2xlarge          │  │    │  │      <compute> instance type    ││ │
│  │  │   - Slurm Controller  │  │    │  │      - one MPI rank per core    ││ │
│  │  │   - SSH access        │  │    │  │      - EFA enabled              ││ │
│  │  │                       │  │    │  │      - Placement Group          ││ │
│  │  └───────────────────────┘  │    │  └─────────────────────────────────┘│ │
│  └──────────────┬──────────────┘    └──────────────────┬──────────────────┘ │
│                 │                                       │                    │
│                 │              ┌───────────────┐        │                    │
│                 └──────────────┤ FSx Lustre    ├────────┘                    │
│                                │ /shared (1.2TB+) │                             │
│                                └───────┬───────┘                             │
└────────────────────────────────────────┼────────────────────────────────────┘
                                         │
                              ┌──────────┴──────────┐
                              │         S3          │
                              │  Input / Output     │
                              └─────────────────────┘
```

## Features

- **Cost-Optimized**: MinCount=0 means you only pay for compute when jobs run
- **EFA Networking**: 100 Gbps low-latency networking for MPI
- **FSx for Lustre**: High-performance shared storage linked to S3
- **Auto-Scaling**: Scale each queue from 0 to its max node count on demand

## Prerequisites

### 1. AWS CLI & Tools

```bash
# Install AWS CLI v2
curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"
unzip awscliv2.zip && sudo ./aws/install

# Install Terraform
curl -fsSL https://releases.hashicorp.com/terraform/1.6.0/terraform_1.6.0_linux_amd64.zip -o terraform.zip
unzip terraform.zip && sudo mv terraform /usr/local/bin/

# Install Packer
curl -fsSL https://releases.hashicorp.com/packer/1.10.0/packer_1.10.0_linux_amd64.zip -o packer.zip
unzip packer.zip && sudo mv packer /usr/local/bin/
```

### 2. ParallelCluster API

Every region needs one ParallelCluster API stack (an API Gateway, a Lambda and their
IAM roles), shared by all the clusters there. It is a Terraform root of its own, so
destroying a cluster never takes it away from the others: once clusters.yaml has a
cluster in the region,

```bash
climorc tf plan  aws-pcluster-api-<region>
climorc tf apply aws-pcluster-api-<region>
```

It deploys AWS's template for the same ParallelCluster version as the clusters and
the AMI (3.14.1; a test keeps the three in step), with IAM admin access off. A stack
created by hand earlier can be adopted instead of recreated:

```bash
climorc tf init aws-pcluster-api-<region>
terraform -chdir=$(climorc tf render aws-pcluster-api-<region>) \
  import aws_cloudformation_stack.pcluster_api ParallelClusterApi
```

### 3. Terraform State Bucket

The `{prefix}-tfstate` S3 bucket must exist before the first deploy; see the
one-time setup in [aws/README.md](../../README.md). The cluster's data bucket
(`{prefix}-model-data-<alias>`) is created by Terraform.

### 4. No SSH key

Access to the head node is SSM (`climorc aws cesm ssh`), so clusters have no EC2 key
pair. For key-based SSH as well, set `key_name:` on the cluster's entry before its
first deploy and put the public key at `~/.ssh/<key_name>.pub`; the deploy imports
it. ParallelCluster cannot add or remove a running cluster's key, so a cluster
created with one keeps `key_name:` for life.

## Deployment

Each cluster is an entry in `clusters.yaml`; climorc renders its Terraform root
(`terraform.tfvars`, `backend.tf`) into the workspace. There is no committed
per-cluster directory to `cd` into and no `.example` file to copy.

```bash
# 1. Create the config root and add an entry for the availability zone.
climorc init --prefix <prefix>
climorc clusters add <alias> -z <availability-zone> --cloud aws --write
#    `clusters add` fills `partitions:` (instance types) from what the AZ offers;
#    known types are in climorc/machines.py.

# 2. (Recommended) build the custom CESM AMI first: `clusters add` then writes the
#    newest one into the entry as `image:`. Without it the default ParallelCluster
#    AMI is used.
climorc aws image build --region <region>

# 3. Review the rendered root, then deploy (Terraform, then Ansible).
climorc clusters render <alias>
climorc aws cluster deploy <alias>
```

Prod reviews the Terraform plan interactively; dev auto-approves. See
[docs/CONFIGURATION.md](../../../docs/CONFIGURATION.md) for every entry key.

## Usage

### Connect to Head Node

```bash
climorc aws cesm ssh --cluster <alias>       # SSM session (keyless)
```

### Run CESM

```bash
# Connect to the head node
climorc aws cesm ssh --cluster <alias>

# Load environment
module load cesm/2.2
# Or: source /opt/cesm/cesm_paths.sh

# Check cluster status
sinfo

# Submit a CESM job (2 nodes, 192 tasks total)
./case.submit                     # from the case directory

# Monitor job
squeue
watch squeue
```

### FSx Data Management

```bash
# View FSx mount
df -h /shared

# Import data from S3 (automatic via AutoImport)
# Files appear in /shared when added to S3 input bucket

# Export data to S3
lfs hsm_archive /shared/cesm/output/my_run/*

# Check export status
aws fsx describe-data-repository-tasks \
  --filters Name=file-system-id,Values=<fsx-id>
```

## Cost Optimization Tips

1. **MinCount=0**: Compute nodes scale to 0 when idle (default)
2. **Spot Instances**: Edit `parallelcluster.tf`, change `CapacityType = "SPOT"`
3. **FSx PERSISTENT_2**: Durable storage that persists after cluster deletion
4. **Single NAT Gateway**: Default config uses one NAT (vs one per AZ)
5. **Destroy when not in use**: `climorc aws cluster destroy <alias>` (dev clusters only)

## File Structure

```
aws/terraform/cesm-hpc/
├── deployment-main.tf          # Shared root wiring (rendered per cluster)
├── modules/                    # networking, iam, storage, cluster, ...
├── scripts/
│   └── submit_cesm.sh         # Slurm job submission
├── configs/
│   ├── config_machines.xml    # CESM machine configuration
│   ├── config_compilers.xml   # CESM compiler configuration
│   └── config_batch.xml       # CESM batch configuration
├── templates/
│   └── cluster-config.yaml.tftpl
└── README.md                   # This file

# AMI build configuration (separate from Terraform)
aws/bakery/cesm-hpc/
├── cesm-slurm.pkr.hcl         # Packer template for custom AMI
└── provision/
    └── ami_cleanup.sh         # ParallelCluster AMI prep
```

## Instance Types

Each Slurm queue runs one of the cluster's `partitions:`, the default first. Core counts and build flags per type are in
[`climorc/machines.py`](../../../climorc/machines.py). AWS HPC types ship with SMT
disabled, so cores = MPI ranks per node. Prices vary by region: check the EC2 pricing page.

## Troubleshooting

### Cluster fails to create

```bash
# Check CloudFormation events
aws cloudformation describe-stack-events \
  --stack-name <cluster> \
  --query 'StackEvents[?ResourceStatus==`CREATE_FAILED`]'

# Check ParallelCluster logs
aws logs tail /aws/parallelcluster/<cluster>-cfn-init --follow
```

### EFA not working

```bash
# On compute node, verify EFA
fi_info -p efa

# Check MPI settings
echo $OMPI_MCA_mtl  # Should be "ofi"
echo $FI_PROVIDER   # Should be "efa"
```

### FSx mount issues

```bash
# Check mount
mount | grep fsx

# Verify security group allows Lustre ports (988, 1021-1023)
# Check FSx file system status in AWS console
```

## Cleanup

```bash
# Destroy a dev cluster (detaches its data bucket first; prod has no destroy path)
climorc aws cluster destroy <alias>

# Delete the region's ParallelCluster API (only once no cluster in the region is left)
climorc tf destroy aws-pcluster-api-<region>
```

## References

- [AWS ParallelCluster Documentation](https://docs.aws.amazon.com/parallelcluster/)
- [CESM Documentation](https://www.cesm.ucar.edu/models/cesm2/)
- [EFA User Guide](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/efa.html)
- [FSx for Lustre](https://docs.aws.amazon.com/fsx/latest/LustreGuide/)
