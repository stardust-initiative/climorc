# =============================================================================
# Terraform Variables — Cluster Module
# =============================================================================

# -----------------------------------------------------------------------------
# General Settings
# -----------------------------------------------------------------------------

variable "aws_region" {
  description = "AWS region to deploy resources"
  type        = string
}

variable "account_id" {
  description = "AWS account ID"
  type        = string
}

variable "environment" {
  description = "Environment name (e.g., dev, staging, prod)"
  type        = string
  default     = "dev"
}

variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
  default     = "cesm-hpc"
}

# -----------------------------------------------------------------------------
# ParallelCluster
# -----------------------------------------------------------------------------

variable "pcluster_api_stack_name" {
  description = "Name of the ParallelCluster API CloudFormation stack"
  type        = string
  default     = "ParallelClusterApi"
}

variable "pcluster_version" {
  description = "AWS ParallelCluster version"
  type        = string
  default     = "3.14.1"
}

variable "deploy_pcluster_ui" {
  description = "Deploy the ParallelCluster UI web interface"
  type        = bool
  default     = false
}

variable "pcluster_ui_stack_name" {
  description = "Name of the ParallelCluster UI CloudFormation stack"
  type        = string
  default     = "ParallelClusterUI"
}

variable "pcluster_ui_admin_email" {
  description = "Admin user email for ParallelCluster UI"
  type        = string
  default     = ""
}

variable "cluster_name" {
  description = "Name of the ParallelCluster cluster"
  type        = string
  default     = "cesm-cluster"

  validation {
    condition     = can(regex("^[a-zA-Z][a-zA-Z0-9-]{0,38}[a-zA-Z0-9]$", var.cluster_name))
    error_message = "Cluster name must be 2-40 characters, start with a letter, and contain only alphanumeric characters and hyphens."
  }
}

# -----------------------------------------------------------------------------
# Networking
# -----------------------------------------------------------------------------

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets (head node)"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for private subnets (compute nodes)"
  type        = list(string)
  default     = ["10.0.10.0/24", "10.0.11.0/24"]
}

variable "enable_nat_gateway" {
  description = "Enable NAT Gateway for private subnet internet access"
  type        = bool
  default     = true
}

variable "single_nat_gateway" {
  description = "Use a single NAT Gateway"
  type        = bool
  default     = true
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

variable "compute_availability_zone" {
  description = "Availability zone for compute nodes (must support HPC instance types)"
  type        = string
}

variable "availability_zone_names" {
  description = "List of available AZ names"
  type        = list(string)
}

# -----------------------------------------------------------------------------
# SSH Access
# -----------------------------------------------------------------------------

variable "key_name" {
  description = "Name of the EC2 key pair for SSH to the head node; empty for none (SSM only)"
  type        = string
  default     = ""
}

variable "public_key_path" {
  description = "Path to the SSH public key file"
  type        = string
  default     = ""
}

# -----------------------------------------------------------------------------
# Head Node Configuration
# -----------------------------------------------------------------------------

variable "head_node_instance_type" {
  description = "Instance type for the head node"
  type        = string
  default     = "c5.2xlarge"
}

variable "head_node_root_volume_size" {
  description = "Root volume size in GB for head node"
  type        = number
  default     = 100
}

variable "rollback_on_failure" {
  description = "Roll back (delete) a cluster whose create fails. False keeps the failed head node and its CloudWatch logs for debugging; the stack must then be deleted before the next deploy."
  type        = bool
  default     = true
}

variable "enable_dcv" {
  description = "Enable NICE DCV remote desktop on head node"
  type        = bool
  default     = true
}

# -----------------------------------------------------------------------------
# Compute Node Configuration
# -----------------------------------------------------------------------------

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

variable "compute_root_volume_size" {
  description = "Root volume size in GB for compute nodes. At least the AMI's own volume (100 GB, aws/bakery volume_size), or ParallelCluster rejects the cluster."
  type        = number
  default     = 100
}

# -----------------------------------------------------------------------------
# Custom AMI
# -----------------------------------------------------------------------------

variable "custom_ami_id" {
  description = "Custom AMI ID built with Packer"
  type        = string
  default     = ""
}

# -----------------------------------------------------------------------------
# FSx for Lustre Configuration
# -----------------------------------------------------------------------------

variable "manage_fsx_externally" {
  description = "Manage FSx as a standalone Terraform resource"
  type        = bool
  default     = false
}

variable "fsx_storage_capacity" {
  description = "FSx for Lustre storage capacity in GB (minimum 1200)"
  type        = number
  default     = 1200

  validation {
    condition     = var.fsx_storage_capacity >= 1200
    error_message = "FSx for Lustre minimum storage capacity is 1200 GB."
  }
}

variable "fsx_deployment_type" {
  description = "FSx deployment type"
  type        = string
  default     = "PERSISTENT_2"

  validation {
    condition     = contains(["SCRATCH_1", "SCRATCH_2", "PERSISTENT_1", "PERSISTENT_2"], var.fsx_deployment_type)
    error_message = "Invalid FSx deployment type."
  }
}

variable "fsx_per_unit_throughput" {
  description = "Throughput per TiB for PERSISTENT deployments"
  type        = number
  default     = 250
}

variable "secret_names" {
  description = "List of Secrets Manager secret names the head node can access"
  type        = list(string)
}

variable "cluster_os" {
  description = "Operating system for the cluster"
  type        = string
  default     = "ubuntu2204"
}

variable "fsx_import_prefix" {
  description = "S3 prefix for FSx import data repository"
  type        = string
  default     = "cesm-input"
}

variable "fsx_export_prefix" {
  description = "S3 prefix for FSx export data repository"
  type        = string
  default     = "output"
}

variable "s3_data_bucket" {
  description = "S3 bucket name for CESM data"
  type        = string
  default     = ""
}

variable "scripts_checksums_secret_name" {
  description = <<-EOT
    Vestigial: passed as the 2nd arg to init_cesm.sh's OnNodeConfigured action.
    The stub init ignores it (the checksum-verify path was removed in #94) and
    the secret itself no longer exists. Retained only because ParallelCluster
    treats OnNodeConfigured.Args as immutable, so an already-deployed cluster
    can't drop the arg without a full recreate. Drops on the next recreate.
  EOT
  type        = string
  default     = "cesm-scripts-checksums"
}

variable "s3_input_bucket" {
  description = "Optional shared S3 bucket the cluster reads CESM input from (read-only). Empty disables the grant; set for clusters whose own data bucket is separate (dev)."
  type        = string
  default     = ""
}

# -----------------------------------------------------------------------------
# Shared Resource Control
# -----------------------------------------------------------------------------

variable "create_storage" {
  description = "Create the S3 bucket and the init_cesm.sh bootstrap object. Set to false for deployments sharing storage with another environment."
  type        = bool
  default     = true
}

variable "create_key_pair" {
  description = "Create EC2 key pair. Set to false for deployments sharing a key pair with another environment."
  type        = bool
  default     = true
}

variable "create_ssm_document" {
  description = "Create SSM Session Manager preferences document. Set to false for deployments sharing the account-level document."
  type        = bool
  default     = true
}

variable "analysis_workstation_role_name" {
  description = "Name for the analysis workstation IAM role and instance profile"
  type        = string
  default     = "ParallelClusterS3Access"
}

variable "shared_ssm_kms_key_alias" {
  description = "KMS key alias of the shared SSM session key (looked up when create_ssm_document = false). The account-wide SSM document references this key, so all head nodes need decrypt access."
  type        = string
  default     = ""
}

variable "shared_ssm_log_group_name" {
  description = "CloudWatch log group name for shared SSM session logs (looked up when create_ssm_document = false)"
  type        = string
  default     = ""
}

# -----------------------------------------------------------------------------
# Tags
# -----------------------------------------------------------------------------

variable "additional_tags" {
  description = "Additional tags to apply to all resources"
  type        = map(string)
  default     = {}
}

# -----------------------------------------------------------------------------
# GuardDuty and Slack Alerts
# -----------------------------------------------------------------------------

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

variable "guardduty_slack_channel_name" {
  description = "Display name for the AWS Chatbot Slack channel configuration"
  type        = string
  default     = "guardduty-alerts"
}

# -----------------------------------------------------------------------------
# Path Configuration (for locating the bootstrap script)
# -----------------------------------------------------------------------------

variable "repo_shared_scripts_dir" {
  description = "Path to repo-level shared/scripts/ directory"
  type        = string
}

variable "cluster_template_dir" {
  description = "Path to the directory containing cluster-config.yaml.tftpl"
  type        = string
}

variable "create_accounting_db" {
  description = "Create the external Slurm accounting DB (RDS MySQL) — non-disruptive."
  type        = bool
  default     = false
}

variable "enable_slurm_accounting" {
  description = "Wire the cluster to the accounting DB (emits Scheduling/SlurmSettings/Database). Requires a compute-fleet stop; apply during a maintenance window."
  type        = bool
  default     = false
}
