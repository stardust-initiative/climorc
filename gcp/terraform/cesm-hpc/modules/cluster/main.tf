# =============================================================================
# CESM HPC Cluster — Composition Module
# =============================================================================
# Composes sub-modules: apis → networking + iam → firewall + storage + observability
# =============================================================================

# -----------------------------------------------------------------------------
# API Enablement
# -----------------------------------------------------------------------------

module "apis" {
  source              = "../apis"
  manage_project_apis = var.manage_project_apis

  project_id = var.project_id
}

# -----------------------------------------------------------------------------
# Networking (depends on APIs)
# -----------------------------------------------------------------------------

module "networking" {
  source = "../networking"

  create_vpc             = var.create_vpc
  existing_network_name  = var.existing_network_name
  existing_subnet_prefix = var.existing_subnet_prefix
  project_id             = var.project_id
  region                 = var.region
  deployment_name        = var.deployment_name
  network_name           = var.network_name
  controller_subnet_cidr = var.controller_subnet_cidr
  compute_subnet_cidr    = var.compute_subnet_cidr
  storage_subnet_cidr    = var.storage_subnet_cidr
  enable_cloud_nat       = var.enable_cloud_nat

  api_services = module.apis.api_services
}

# -----------------------------------------------------------------------------
# IAM (depends on APIs)
# -----------------------------------------------------------------------------

module "iam" {
  source             = "../iam"
  isolated_readiness = var.isolated_readiness

  project_id                       = var.project_id
  service_account_name             = var.service_account_name
  workstation_service_account_name = var.workstation_service_account_name

  api_services = module.apis.api_services
}

# -----------------------------------------------------------------------------
# Firewall (depends on networking)
# -----------------------------------------------------------------------------

module "firewall" {
  source = "../firewall"

  project_id      = var.project_id
  deployment_name = var.deployment_name
  network_name    = module.networking.network_name
  vpc_cidr        = var.vpc_cidr
}

# -----------------------------------------------------------------------------
# Storage (depends on APIs + IAM)
# -----------------------------------------------------------------------------

module "storage" {
  source                      = "../storage"
  grant_storage_transfer_read = var.grant_storage_transfer_read

  project_id      = var.project_id
  region          = var.region
  gcs_data_bucket = var.gcs_data_bucket
  # `cluster` label = the compute nodesets' label, so native Billing Reports attribute
  # bucket (storage) spend to the cluster instead of leaving it unattributed.
  additional_labels = merge(var.additional_labels, { cluster = var.deployment_name, component = "storage" })

  cluster_service_account_email     = module.iam.cluster_service_account_email
  workstation_service_account_email = module.iam.analysis_workstation_service_account_email

  api_services = module.apis.api_services
}

# -----------------------------------------------------------------------------
# Observability (long-retention bucket for the collector's job records)
# -----------------------------------------------------------------------------

module "observability" {
  source = "../observability"

  project_id   = var.project_id
  cluster_name = var.deployment_name

  depends_on = [module.apis]
}
