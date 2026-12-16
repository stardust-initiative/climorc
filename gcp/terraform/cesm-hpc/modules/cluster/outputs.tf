# =============================================================================
# Terraform Outputs — Cluster Module
# =============================================================================
# Consolidated outputs from sub-modules
# =============================================================================

# -----------------------------------------------------------------------------
# Networking
# -----------------------------------------------------------------------------

output "network_name" {
  description = "VPC network name"
  value       = module.networking.network_name
}

output "network_id" {
  description = "VPC network ID"
  value       = module.networking.network_id
}

output "network_self_link" {
  description = "VPC network self link"
  value       = module.networking.network_self_link
}

output "controller_subnet_name" {
  description = "Controller subnet name"
  value       = module.networking.controller_subnet_name
}

output "controller_subnet_id" {
  description = "Controller subnet ID"
  value       = module.networking.controller_subnet_id
}

output "compute_subnet_name" {
  description = "Compute subnet name"
  value       = module.networking.compute_subnet_name
}

output "compute_subnet_id" {
  description = "Compute subnet ID"
  value       = module.networking.compute_subnet_id
}

output "storage_subnet_name" {
  description = "Storage subnet name"
  value       = module.networking.storage_subnet_name
}

output "storage_subnet_id" {
  description = "Storage subnet ID"
  value       = module.networking.storage_subnet_id
}

output "router_name" {
  description = "Cloud Router name"
  value       = module.networking.router_name
}

output "nat_name" {
  description = "Cloud NAT name"
  value       = module.networking.nat_name
}

output "private_service_connection_name" {
  description = "Private service connection peering name"
  value       = module.networking.private_service_connection_name
}

# -----------------------------------------------------------------------------
# Firewall
# -----------------------------------------------------------------------------

output "firewall_rules" {
  description = "List of firewall rule names"
  value       = module.firewall.firewall_rules
}

# -----------------------------------------------------------------------------
# IAM
# -----------------------------------------------------------------------------

output "cluster_service_account_email" {
  description = "Email of the cluster service account"
  value       = module.iam.cluster_service_account_email
}

output "cluster_service_account_id" {
  description = "Unique ID of the cluster service account"
  value       = module.iam.cluster_service_account_id
}

output "analysis_workstation_service_account_email" {
  description = "Email of the analysis workstation service account"
  value       = module.iam.analysis_workstation_service_account_email
}

# -----------------------------------------------------------------------------
# Storage
# -----------------------------------------------------------------------------

output "gcs_data_bucket_name" {
  description = "Name of the CESM data GCS bucket"
  value       = module.storage.gcs_data_bucket_name
}

output "gcs_data_bucket_url" {
  description = "URL of the CESM data GCS bucket"
  value       = module.storage.gcs_data_bucket_url
}

output "gcs_input_path" {
  description = "GCS path for CESM input data"
  value       = module.storage.gcs_input_path
}

output "gcs_output_path" {
  description = "GCS path for CESM output archives"
  value       = module.storage.gcs_output_path
}

# -----------------------------------------------------------------------------
# Cluster Connection Information
# -----------------------------------------------------------------------------

output "connection_info" {
  description = "Connection information for the cluster"
  value = {
    deployment_name = var.deployment_name
    project_id      = var.project_id
    region          = var.region
    zone            = var.zone
    access_method   = "IAP tunnel + OS Login (no public IP)"
    iap_tunnel      = "gcloud compute ssh ${var.deployment_name}-controller --tunnel-through-iap --zone ${var.zone}"
  }
}

output "infrastructure" {
  description = "Infrastructure resource IDs"
  value = {
    project_id   = var.project_id
    network_name = module.networking.network_name
    region       = var.region
    zone         = var.zone
  }
}

output "cluster_details" {
  description = "Cluster configuration details"
  value = {
    deployment_name      = var.deployment_name
    region               = var.region
    controller_type      = var.controller_machine_type
    max_nodes            = var.compute_max_count
    storage_capacity_gib = var.shared_storage_capacity_gib
    storage_mount        = var.shared_storage_mount_path
  }
}

output "gcs_buckets" {
  description = "GCS bucket configuration"
  value = {
    data_bucket = module.storage.gcs_data_bucket_name
    input_path  = module.storage.gcs_input_path
    output_path = module.storage.gcs_output_path
  }
}

output "quick_reference" {
  description = "Quick reference for common operations"
  value       = <<-EOT

    ==================== CESM HPC Cluster Quick Reference (GCP) ====================

    CONNECT TO CONTROLLER (IAP + OS Login, no public IP):
      gcloud compute ssh ${var.deployment_name}-controller --tunnel-through-iap --zone ${var.zone}

    SHARED STORAGE (Managed Lustre):
      Mount Point: ${var.shared_storage_mount_path}
      Capacity: ${var.shared_storage_capacity_gib} GiB

    GCS BUCKETS:
      Data Bucket: gs://${var.gcs_data_bucket}
      Input Path: gs://${var.gcs_data_bucket}/input
      Output Path: gs://${var.gcs_data_bucket}/output/runs

    SLURM COMMANDS:
      sinfo                    # View queue status
      squeue                   # View running jobs
      sbatch submit_cesm.sh    # Submit CESM job
      scancel <job_id>         # Cancel job

    CESM PATHS:
      CESM Install: ${var.shared_storage_mount_path}/cesm/CESM2.1.5
      Cases: ${var.shared_storage_mount_path}/cesm/cases
      Input Data: ${var.shared_storage_mount_path}/cesm/inputdata

    SYNC DATA:
      sync-input               # Sync input data from GCS
      sync-cesm-data -c CASE   # Upload case output to GCS

    =========================================================================
  EOT
}

output "job_records_bucket" {
  description = "Log bucket holding the cluster's job records"
  value       = module.observability.job_records_bucket
}
