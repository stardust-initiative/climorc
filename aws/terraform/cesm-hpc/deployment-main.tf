# =============================================================================
# AWS CESM HPC Deployment (shared template)
# =============================================================================
# Root configuration shared by all AWS CESM HPC deployments.
# Each deployment symlinks this file and provides its own terraform.tfvars.
# =============================================================================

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

    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }

    local = {
      source  = "hashicorp/local"
      version = "~> 2.4"
    }
  }
}

# -----------------------------------------------------------------------------
# Providers
# -----------------------------------------------------------------------------

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile

  # Every resource of the cluster carries its name: the cost-allocation tag Cost
  # Explorer and the CUR group by (docs/cost.md#labels). ParallelCluster's own
  # resources get the same set from the cluster config's `Tags`.
  default_tags {
    tags = {
      Cluster     = var.cluster_name
      Project     = "cesm-hpc"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

provider "aws-parallelcluster" {
  region         = var.aws_region
  profile        = var.aws_profile
  api_stack_name = var.pcluster_api_stack_name
  role_arn       = local.pcluster_role_arn
}

provider "random" {}
provider "local" {}

# -----------------------------------------------------------------------------
# Data Sources
# -----------------------------------------------------------------------------

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

data "aws_availability_zones" "available" {
  state = "available"

  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

# -----------------------------------------------------------------------------
# Variables
# -----------------------------------------------------------------------------

variable "aws_region" {
  description = "AWS region to deploy resources"
  type        = string
}

variable "aws_profile" {
  description = "AWS CLI profile to use (leave empty for default)"
  type        = string
  default     = ""
}

variable "environment" {
  description = "Environment name"
  type        = string
  default     = "prod"
}

variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
  default     = "cesm-hpc"
}

variable "cluster_name" {
  description = "Name of the ParallelCluster cluster"
  type        = string
  default     = "cesm-cluster"
}

variable "pcluster_api_stack_name" {
  description = "Name of the ParallelCluster API CloudFormation stack"
  type        = string
  default     = "ParallelClusterApi"
}

variable "pcluster_role_arn" {
  description = "IAM role ARN the ParallelCluster API provider assumes. Empty reads the API stack's ParallelClusterApiUserRole output."
  type        = string
  default     = ""
}

# The role the ParallelCluster API stack created; read here so no one copies an
# account-specific ARN into config.
data "aws_cloudformation_stack" "pcluster_api" {
  count = var.pcluster_role_arn == "" ? 1 : 0
  name  = var.pcluster_api_stack_name
}

locals {
  pcluster_role_arn = var.pcluster_role_arn != "" ? var.pcluster_role_arn : data.aws_cloudformation_stack.pcluster_api[0].outputs["ParallelClusterApiUserRole"]
}

variable "pcluster_version" {
  description = "AWS ParallelCluster version"
  type        = string
  default     = "3.14.1"
}

variable "prefix" {
  description = "Org-naming prefix for {prefix}-* resource names (data bucket, the ParallelCluster key). Default 'myorg' is a placeholder — set it (e.g. in terraform.tfvars) to your org. Object-store buckets are globally unique, so a forgotten override fails safely rather than colliding with real data."
  type        = string
  default     = "myorg"
}

variable "key_name" {
  description = "EC2 key-pair name for SSH to the head node. Empty: no key (access is SSM, keyless). A literal {prefix} is resolved."
  type        = string
  default     = ""
}

variable "public_key_path" {
  description = "Path to the SSH public key file. Empty composes ~/.ssh/{prefix}-cesm-parallelcluster.pub."
  type        = string
  default     = ""
}

variable "s3_data_bucket" {
  description = "S3 bucket name for CESM data. Empty composes {prefix}-cesm-data."
  type        = string
  default     = ""
}

variable "scripts_checksums_secret_name" {
  description = "Vestigial init_cesm.sh OnNodeConfigured 2nd arg; ignored by the stub init and the secret is gone (#94). Kept because ParallelCluster forbids changing OnNodeConfigured.Args in-place; drops on the next cluster recreate."
  type        = string
  default     = "cesm-scripts-checksums"
}

variable "s3_input_bucket" {
  description = "Optional shared S3 bucket the cluster reads CESM input from (read-only). Dev clusters set this to the input master since their own data bucket is separate; empty (prod default) grants nothing extra."
  type        = string
  default     = ""
}

variable "compute_availability_zone" {
  description = "Availability zone for compute nodes"
  type        = string
}

variable "create_vpc" {
  description = "Create a new VPC (false = use existing VPC by name)"
  type        = bool
  default     = true
}

variable "existing_vpc_name" {
  description = "Name tag of existing VPC to use when create_vpc = false"
  type        = string
  default     = ""
}

variable "head_node_instance_type" {
  description = "Instance type for the head node"
  type        = string
  default     = "c5.2xlarge"
}

variable "compute_queues" {
  description = <<-EOT
    Slurm queues, the default first: one compute resource each, EFA, placement group.
    climorc renders them from the cluster's `partitions:` in clusters.yaml.
  EOT
  type = list(object({
    name             = string
    compute_resource = string
    instance_type    = string
    min_count        = number
    max_count        = number
  }))
}

variable "custom_ami_id" {
  description = "Custom AMI ID built with Packer"
  type        = string
  default     = ""
}

variable "compute_root_volume_size" {
  description = "Root volume size in GB for compute nodes. At least the AMI's own volume (100 GB, aws/bakery volume_size), or ParallelCluster rejects the cluster."
  type        = number
  default     = 100
}

variable "enable_guardduty" {
  description = "Enable AWS GuardDuty threat detection"
  type        = bool
  default     = true
}

variable "slack_workspace_id" {
  description = "Slack workspace ID from AWS Chatbot console"
  type        = string
  default     = ""
}

variable "slack_channel_id" {
  description = "Slack channel ID for GuardDuty alerts"
  type        = string
  default     = ""
}

variable "manage_fsx_externally" {
  description = "Manage FSx as a standalone Terraform resource"
  type        = bool
  default     = false
}

variable "deploy_pcluster_ui" {
  description = "Deploy the ParallelCluster UI web interface"
  type        = bool
  default     = false
}

variable "pcluster_ui_admin_email" {
  description = "Admin user email for ParallelCluster UI"
  type        = string
  default     = ""
}

variable "secret_names" {
  description = "Secrets Manager secret names the head node can read. climorc derives them (cesm_mods deploy keys, `secrets:`)."
  type        = list(string)
  default     = []
}

variable "rollback_on_failure" {
  description = "Roll back (delete) a cluster whose create fails. False keeps the failed head node and its CloudWatch logs for debugging; the stack must then be deleted before the next deploy."
  type        = bool
  default     = true
}

variable "create_key_pair" {
  description = "Create EC2 key pair"
  type        = bool
  default     = true
}

variable "create_ssm_document" {
  description = "Create SSM Session Manager preferences document"
  type        = bool
  default     = true
}

variable "analysis_workstation_role_name" {
  description = "Name for the analysis workstation IAM role and instance profile"
  type        = string
  default     = "ParallelClusterS3Access"
}

variable "shared_ssm_kms_key_alias" {
  description = "KMS key alias of the shared SSM session key"
  type        = string
  default     = ""
}

variable "shared_ssm_log_group_name" {
  description = "CloudWatch log group name for shared SSM session logs"
  type        = string
  default     = ""
}

variable "fsx_storage_capacity" {
  description = "FSx for Lustre storage capacity in GB (minimum 1200)"
  type        = number
  default     = 1200
}

variable "repo_shared_scripts_dir" {
  description = <<-EOT
    Absolute path to climorc's shared/scripts directory (the node bootstrap scripts
    this root uploads). Empty falls back to a fixed offset from this root, which only
    holds for a deployment directory kept inside the climorc tree; climorc passes the
    real location as TF_VAR_repo_shared_scripts_dir so a root rendered anywhere works.
  EOT
  type        = string
  default     = ""
}

variable "additional_tags" {
  description = "Additional tags to apply to all resources"
  type        = map(string)
  default     = {}
}

# -----------------------------------------------------------------------------
# Composed {prefix}-* names — an explicit value wins; otherwise compose from prefix.
# -----------------------------------------------------------------------------

locals {
  # An explicit value wins; empty composes the conventional {prefix}-* default.
  # Either way a literal `{prefix}` inside the value is then resolved against
  # var.prefix — the same templating clusters.yaml and bucket-sync.yaml use — so a
  # deployment whose name does not fit the default convention (e.g. the dev data
  # bucket) can still be written without naming the org.
  _key_name        = var.key_name
  _public_key_path = var.public_key_path != "" ? var.public_key_path : "~/.ssh/${var.prefix}-cesm-parallelcluster.pub"
  _s3_data_bucket  = var.s3_data_bucket != "" ? var.s3_data_bucket : "${var.prefix}-cesm-data"

  key_name        = replace(local._key_name, "{prefix}", var.prefix)
  public_key_path = replace(local._public_key_path, "{prefix}", var.prefix)
  s3_data_bucket  = replace(local._s3_data_bucket, "{prefix}", var.prefix)
  s3_input_bucket = replace(var.s3_input_bucket, "{prefix}", var.prefix)
}

# -----------------------------------------------------------------------------
# Cluster Module
# -----------------------------------------------------------------------------

locals {
  repo_shared_scripts_dir = var.repo_shared_scripts_dir != "" ? var.repo_shared_scripts_dir : "${path.module}/../../../../../shared/scripts"
}

module "cluster" {
  source = "../../modules/cluster"

  aws_region   = var.aws_region
  account_id   = data.aws_caller_identity.current.account_id
  environment  = var.environment
  project_name = var.project_name

  # ParallelCluster
  cluster_name            = var.cluster_name
  create_accounting_db    = var.create_accounting_db
  enable_slurm_accounting = var.enable_slurm_accounting
  pcluster_api_stack_name = var.pcluster_api_stack_name
  pcluster_version        = var.pcluster_version

  # Networking
  create_vpc                = var.create_vpc
  existing_vpc_name         = var.existing_vpc_name
  compute_availability_zone = var.compute_availability_zone
  availability_zone_names   = data.aws_availability_zones.available.names

  # Sizing
  compute_queues          = var.compute_queues
  head_node_instance_type = var.head_node_instance_type

  # SSH
  key_name        = local.key_name
  public_key_path = local.public_key_path

  # Secrets
  secret_names = var.secret_names

  # Storage
  s3_data_bucket                = local.s3_data_bucket
  scripts_checksums_secret_name = var.scripts_checksums_secret_name
  s3_input_bucket               = local.s3_input_bucket
  custom_ami_id                 = var.custom_ami_id
  compute_root_volume_size      = var.compute_root_volume_size
  manage_fsx_externally         = var.manage_fsx_externally

  # ParallelCluster UI
  deploy_pcluster_ui      = var.deploy_pcluster_ui
  pcluster_ui_admin_email = var.pcluster_ui_admin_email

  # GuardDuty
  enable_guardduty   = var.enable_guardduty
  slack_workspace_id = var.slack_workspace_id
  slack_channel_id   = var.slack_channel_id

  # FSx
  fsx_storage_capacity = var.fsx_storage_capacity

  # Shared resource control
  create_key_pair                = var.create_key_pair
  rollback_on_failure            = var.rollback_on_failure
  create_ssm_document            = var.create_ssm_document
  analysis_workstation_role_name = var.analysis_workstation_role_name
  shared_ssm_kms_key_alias       = var.shared_ssm_kms_key_alias
  shared_ssm_log_group_name      = var.shared_ssm_log_group_name

  # Tags
  additional_tags = var.additional_tags

  # Path configuration
  repo_shared_scripts_dir = local.repo_shared_scripts_dir
  cluster_template_dir    = "${path.module}/../../templates"
}

# -----------------------------------------------------------------------------
# Outputs
# -----------------------------------------------------------------------------

output "observability" {
  description = "Where the collector ships: Managed Prometheus query URL and CloudWatch log groups"
  value       = module.cluster.observability
}

output "connection_info" {
  description = "Connection information for the cluster"
  value       = module.cluster.connection_info
}

output "infrastructure" {
  description = "Infrastructure resource IDs"
  value       = module.cluster.infrastructure
}

output "cluster_details" {
  description = "Cluster configuration details"
  value       = module.cluster.cluster_details
}

output "s3_bucket" {
  description = "S3 bucket configuration"
  value       = module.cluster.s3_bucket
}

output "quick_reference" {
  description = "Quick reference for common operations"
  value       = module.cluster.quick_reference
}

output "vpc_id" {
  description = "VPC ID"
  value       = module.cluster.vpc_id
}

output "public_subnet_ids" {
  description = "List of public subnet IDs"
  value       = module.cluster.public_subnet_ids
}

output "private_subnet_ids" {
  description = "List of private subnet IDs"
  value       = module.cluster.private_subnet_ids
}

output "public_subnet_id" {
  description = "First public subnet ID (for head node)"
  value       = module.cluster.public_subnet_id
}

output "private_subnet_id" {
  description = "First private subnet ID (for compute nodes)"
  value       = module.cluster.private_subnet_id
}

output "nat_gateway_ips" {
  description = "NAT Gateway Elastic IPs"
  value       = module.cluster.nat_gateway_ips
}

output "head_node_security_group_id" {
  description = "Head node security group ID"
  value       = module.cluster.head_node_security_group_id
}

output "compute_node_security_group_id" {
  description = "Compute node security group ID"
  value       = module.cluster.compute_node_security_group_id
}

output "fsx_security_group_id" {
  description = "FSx security group ID"
  value       = module.cluster.fsx_security_group_id
}

output "analysis_workstation_instance_profile_name" {
  description = "Name of the analysis workstation instance profile"
  value       = module.cluster.analysis_workstation_instance_profile_name
}

output "cesm_s3_access_policy_arn" {
  description = "ARN of the CESM S3 access policy"
  value       = module.cluster.cesm_s3_access_policy_arn
}

output "fsx_management_policy_arn" {
  description = "ARN of the FSx management policy"
  value       = module.cluster.fsx_management_policy_arn
}

output "head_node_additional_policy_arn" {
  description = "ARN of the head node additional policy"
  value       = module.cluster.head_node_additional_policy_arn
}

output "cesm_init_script_s3_url" {
  description = "S3 URL for the CESM init script"
  value       = module.cluster.cesm_init_script_s3_url
}

output "s3_data_bucket_name" {
  description = "Name of the CESM data S3 bucket"
  value       = module.cluster.s3_data_bucket_name
}

output "s3_data_bucket_arn" {
  description = "ARN of the CESM data S3 bucket"
  value       = module.cluster.s3_data_bucket_arn
}

output "fsx_backup_path" {
  description = "S3 path for FSx backups"
  value       = module.cluster.fsx_backup_path
}

output "fsx_file_system_id" {
  description = "FSx for Lustre file system ID"
  value       = module.cluster.fsx_file_system_id
}

output "fsx_dns_name" {
  description = "FSx for Lustre DNS name"
  value       = module.cluster.fsx_dns_name
}

output "fsx_mount_name" {
  description = "FSx for Lustre mount name"
  value       = module.cluster.fsx_mount_name
}

output "fsx_managed_by" {
  description = "FSx management method"
  value       = module.cluster.fsx_managed_by
}

output "cluster_name" {
  description = "ParallelCluster cluster name"
  value       = module.cluster.cluster_name
}

output "clusters" {
  description = "ParallelCluster cluster details"
  value       = module.cluster.clusters
}

output "pcluster_api_stack_name_output" {
  description = "Name of the ParallelCluster API CloudFormation stack"
  value       = module.cluster.pcluster_api_stack_name
}

output "fsx_mount_point" {
  description = "FSx for Lustre mount point"
  value       = module.cluster.fsx_mount_point
}

output "ssh_key_name" {
  description = "SSH key name"
  value       = module.cluster.ssh_key_name
}

output "key_pair_name" {
  description = "Name of the EC2 key pair"
  value       = module.cluster.key_pair_name
}

output "pcluster_ui_url" {
  description = "ParallelCluster UI URL (if deployed)"
  value       = module.cluster.pcluster_ui_url
}

output "pcluster_ui_stack_name_output" {
  description = "Name of the ParallelCluster UI CloudFormation stack"
  value       = module.cluster.pcluster_ui_stack_name
}

variable "create_accounting_db" {
  description = "Create the external Slurm accounting DB (non-disruptive)."
  type        = bool
  default     = false
}

variable "enable_slurm_accounting" {
  description = "Wire the cluster to the accounting DB (requires a compute-fleet stop)."
  type        = bool
  default     = false
}
