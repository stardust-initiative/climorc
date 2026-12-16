# =============================================================================
# Terraform Outputs — Cluster Module
# =============================================================================

# -----------------------------------------------------------------------------
# Networking
# -----------------------------------------------------------------------------

output "vpc_id" {
  description = "VPC ID"
  value       = module.networking.vpc_id
}

output "public_subnet_ids" {
  description = "List of public subnet IDs"
  value       = module.networking.public_subnet_ids
}

output "private_subnet_ids" {
  description = "List of private subnet IDs"
  value       = module.networking.private_subnet_ids
}

output "public_subnet_id" {
  description = "First public subnet ID (for head node)"
  value       = module.networking.public_subnet_id
}

output "private_subnet_id" {
  description = "First private subnet ID (for compute nodes)"
  value       = module.networking.private_subnet_id
}

output "nat_gateway_ips" {
  description = "NAT Gateway Elastic IPs"
  value       = module.networking.nat_gateway_ips
}

# -----------------------------------------------------------------------------
# Security Groups
# -----------------------------------------------------------------------------

output "head_node_security_group_id" {
  description = "Head node security group ID"
  value       = module.security_groups.head_node_security_group_id
}

output "compute_node_security_group_id" {
  description = "Compute node security group ID"
  value       = module.security_groups.compute_node_security_group_id
}

output "fsx_security_group_id" {
  description = "FSx security group ID"
  value       = module.security_groups.fsx_security_group_id
}

# -----------------------------------------------------------------------------
# IAM
# -----------------------------------------------------------------------------

output "analysis_workstation_instance_profile_name" {
  description = "Name of the analysis workstation instance profile"
  value       = module.iam.analysis_workstation_instance_profile_name
}

output "cesm_s3_access_policy_arn" {
  description = "ARN of the CESM S3 access policy"
  value       = module.iam.cesm_s3_access_policy_arn
}

output "fsx_management_policy_arn" {
  description = "ARN of the FSx management policy"
  value       = module.iam.fsx_management_policy_arn
}

output "head_node_additional_policy_arn" {
  description = "ARN of the head node additional policy"
  value       = module.iam.head_node_additional_policy_arn
}

# -----------------------------------------------------------------------------
# Storage
# -----------------------------------------------------------------------------

output "cesm_init_script_s3_url" {
  description = "S3 URL for the CESM init script"
  value       = module.storage.cesm_init_script_s3_url
}

output "s3_data_bucket_name" {
  description = "Name of the CESM data S3 bucket"
  value       = module.storage.s3_data_bucket_name
}

output "s3_data_bucket_arn" {
  description = "ARN of the CESM data S3 bucket"
  value       = module.storage.s3_data_bucket_arn
}

output "fsx_backup_path" {
  description = "S3 path for FSx backups"
  value       = module.storage.fsx_backup_path
}

# -----------------------------------------------------------------------------
# FSx
# -----------------------------------------------------------------------------

output "fsx_file_system_id" {
  description = "FSx for Lustre file system ID (when managed externally)"
  value       = var.manage_fsx_externally ? aws_fsx_lustre_file_system.cesm[0].id : null
}

output "fsx_dns_name" {
  description = "FSx for Lustre DNS name"
  value       = var.manage_fsx_externally ? aws_fsx_lustre_file_system.cesm[0].dns_name : null
}

output "fsx_mount_name" {
  description = "FSx for Lustre mount name"
  value       = var.manage_fsx_externally ? aws_fsx_lustre_file_system.cesm[0].mount_name : null
}

output "fsx_managed_by" {
  description = "Indicates whether FSx is managed by Terraform or ParallelCluster"
  value       = var.manage_fsx_externally ? "terraform" : "parallelcluster"
}

# -----------------------------------------------------------------------------
# Cluster
# -----------------------------------------------------------------------------

output "cluster_name" {
  description = "ParallelCluster cluster name"
  value       = var.cluster_name
}

output "clusters" {
  description = "ParallelCluster cluster details"
  value       = module.pcluster.clusters
}

output "pcluster_api_stack_name" {
  description = "Name of the ParallelCluster API CloudFormation stack"
  value       = var.pcluster_api_stack_name
}

output "fsx_mount_point" {
  description = "FSx for Lustre mount point"
  value       = "/shared"
}

output "ssh_key_name" {
  description = "SSH key name for connecting to the head node"
  value       = var.key_name
}

output "key_pair_name" {
  description = "Name of the EC2 key pair"
  value       = var.key_name
}

output "pcluster_ui_url" {
  description = "ParallelCluster UI URL (if deployed)"
  value       = var.deploy_pcluster_ui ? aws_cloudformation_stack.pcluster_ui[0].outputs["ParallelClusterUIUrl"] : null
}

output "pcluster_ui_stack_name" {
  description = "Name of the ParallelCluster UI CloudFormation stack"
  value       = var.deploy_pcluster_ui ? aws_cloudformation_stack.pcluster_ui[0].name : null
}

# -----------------------------------------------------------------------------
# Connection & Reference
# -----------------------------------------------------------------------------

output "connection_info" {
  description = "Connection information for the cluster"
  value = {
    cluster_name = var.cluster_name
    ssm_command  = "climorc aws cesm ssh"
    dcv_enabled  = var.enable_dcv
    dcv_port     = var.enable_dcv ? 8443 : null
  }
}

output "infrastructure" {
  description = "Infrastructure resource IDs"
  value = {
    vpc_id                         = module.networking.vpc_id
    public_subnet_ids              = module.networking.public_subnet_ids
    private_subnet_ids             = module.networking.private_subnet_ids
    head_node_security_group_id    = module.security_groups.head_node_security_group_id
    compute_node_security_group_id = module.security_groups.compute_node_security_group_id
    fsx_security_group_id          = module.security_groups.fsx_security_group_id
  }
}

output "cluster_details" {
  description = "Cluster configuration details"
  value = {
    cluster_name      = var.cluster_name
    region            = var.aws_region
    head_node_type    = var.head_node_instance_type
    compute_node_type = var.compute_queues[0].instance_type
    max_nodes         = var.compute_queues[0].max_count
    fsx_capacity_gb   = var.fsx_storage_capacity
    fsx_mount         = "/shared"
  }
}

output "s3_bucket" {
  description = "S3 bucket configuration"
  value = {
    bucket_name = var.s3_data_bucket
    input_path  = "s3://${var.s3_data_bucket}/cesm-input"
    output_path = "s3://${var.s3_data_bucket}/output"
  }
}

output "quick_reference" {
  description = "Quick reference for common operations"
  value       = <<-EOT

    ==================== CESM HPC Cluster Quick Reference ====================

    CONNECT TO HEAD NODE (SSM):
      climorc aws cesm ssh

    NICE DCV (Remote Desktop):
      ${var.enable_dcv ? "URL: https://<HEAD_NODE_IP>:8443" : "Disabled"}
      ${var.enable_dcv ? "Get one-time password: dcv list-sessions && dcv create-session mysession" : ""}

    FSx FOR LUSTRE:
      Mount Point: /shared
      Capacity: ${var.fsx_storage_capacity} GB
      Data Bucket: ${var.s3_data_bucket}
      Input Path: s3://${var.s3_data_bucket}/cesm-input
      Output Path: s3://${var.s3_data_bucket}/output

    SLURM COMMANDS:
      sinfo                    # View queue status
      squeue                   # View running jobs
      sbatch submit_cesm.sh    # Submit CESM job
      scancel <job_id>         # Cancel job

    CESM ENVIRONMENT:
      module load cesm/2.2
      source /opt/cesm/cesm_paths.sh

    ARCHIVE TO S3:
      lfs hsm_archive /shared/cesm/output/*

    =========================================================================
  EOT
}

output "observability" {
  description = "Where the collector ships: Managed Prometheus query URL and CloudWatch log groups"
  value = {
    prometheus_query_url = module.observability.prometheus_query_url
    log_groups           = module.observability.log_groups
  }
}
