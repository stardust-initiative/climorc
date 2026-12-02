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
│  │  │   c5.2xlarge          │  │    │  │      hpc7a.96xlarge             ││ │
│  │  │   - Slurm Controller  │  │    │  │      - 192 cores each           ││ │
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
- **Auto-Scaling**: Scale from 0 to 50 hpc6a nodes on demand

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

Deploy the ParallelCluster API CloudFormation stack:

```bash
aws cloudformation create-stack \
  --stack-name ParallelClusterApi \
  --template-url https://parallelcluster.s3.amazonaws.com/parallelcluster/3.10.0/api/parallelcluster-api.yaml \
  --capabilities CAPABILITY_NAMED_IAM CAPABILITY_AUTO_EXPAND \
  --parameters ParameterKey=EnableIamAdminAccess,ParameterValue=true

# Wait for stack creation
aws cloudformation wait stack-create-complete --stack-name ParallelClusterApi
```

### 3. Create S3 Buckets

```bash
# Create input bucket (for CESM input data)
aws s3 mb s3://my-cesm-input-bucket

# Create output bucket (for CESM results)
aws s3 mb s3://my-cesm-output-bucket
```

### 4. Create EC2 Key Pair

```bash
aws ec2 create-key-pair \
  --key-name cesm-cluster-key \
  --query 'KeyMaterial' \
  --output text > ~/.ssh/cesm-cluster-key.pem

chmod 400 ~/.ssh/cesm-cluster-key.pem
```

## Deployment

### Option A: Use Default ParallelCluster AMI (Faster)

```bash
# Initialize Terraform
terraform init -backend-config=backend.hcl

# Create terraform.tfvars
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your settings

# Review the plan
terraform plan

# Deploy
terraform apply
```

### Option B: Build Custom AMI First (Recommended for Production)

```bash
# 1. Build the custom CESM AMI (from repo root)
cd aws/bakery/cesm-hpc
packer init cesm-slurm.pkr.hcl
packer build -var 'aws_region=us-east-1' cesm-slurm.pkr.hcl

# Note the AMI ID from the output
# Example: ami-0123456789abcdef0

# 2. Deploy infrastructure with custom AMI
cd ../../terraform/cesm-hpc
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars and set custom_ami_id

terraform init -backend-config=backend.hcl
terraform plan
terraform apply
```

## Usage

### Connect to Head Node

```bash
# SSH
ssh -i ~/.ssh/cesm-cluster-key.pem ec2-user@<head-node-ip>

# Or get the IP from Terraform
terraform output -raw connection_info
```

### Run CESM

```bash
# SSH to head node
ssh -i ~/.ssh/cesm-cluster-key.pem ec2-user@<head-node-ip>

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
5. **Destroy when not in use**: `terraform destroy` when done

## File Structure

```
aws/terraform/cesm-hpc/
├── *.tf                        # Terraform configuration files
├── scripts/
│   ├── init_cesm.sh           # Head node initialization
│   ├── submit_cesm.sh         # Slurm job submission
│   ├── sync_input.sh          # Input data sync from S3
│   └── sync_output.sh         # Output data sync to S3
├── configs/
│   ├── config_machines.xml    # CESM machine configuration
│   ├── config_compilers.xml   # CESM compiler configuration
│   └── config_batch.xml       # CESM batch configuration
├── templates/
│   └── cluster-config.yaml.tftpl
├── generated/
│   └── cluster-config.yaml
└── README.md                   # This file

# AMI build configuration (separate from Terraform)
aws/bakery/cesm-hpc/
├── cesm-slurm.pkr.hcl         # Packer template for custom AMI
└── provision/
    └── ami_cleanup.sh         # ParallelCluster AMI prep
```

## Instance Details: hpc7a.96xlarge

| Specification | Value |
|--------------|-------|
| vCPUs | 192 (physical cores, no HT) |
| Memory | 768 GB |
| Network | EFA, 300 Gbps |
| Storage | EBS-only |
| Price | ~$5.76/hr (on-demand, eu-north-1) |

## Troubleshooting

### Cluster fails to create

```bash
# Check CloudFormation events
aws cloudformation describe-stack-events \
  --stack-name cesm-cluster \
  --query 'StackEvents[?ResourceStatus==`CREATE_FAILED`]'

# Check ParallelCluster logs
aws logs tail /aws/parallelcluster/cesm-cluster-cfn-init --follow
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
# Destroy all resources
terraform destroy

# Delete ParallelCluster API (optional)
aws cloudformation delete-stack --stack-name ParallelClusterApi

# Delete S3 buckets (if no longer needed)
aws s3 rb s3://my-cesm-input-bucket --force
aws s3 rb s3://my-cesm-output-bucket --force
```

## References

- [AWS ParallelCluster Documentation](https://docs.aws.amazon.com/parallelcluster/)
- [CESM Documentation](https://www.cesm.ucar.edu/models/cesm2/)
- [EFA User Guide](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/efa.html)
- [FSx for Lustre](https://docs.aws.amazon.com/fsx/latest/LustreGuide/)
