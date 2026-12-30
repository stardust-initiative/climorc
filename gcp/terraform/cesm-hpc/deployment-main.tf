# =============================================================================
# Shared Deployment Configuration
# =============================================================================
# Root configuration for all CESM HPC cluster deployments.
# Deployment-specific values are set in terraform.tfvars.
# Symlinked as main.tf from each deployment directory.
# =============================================================================

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.5"
    }

    google-beta = {
      source  = "hashicorp/google-beta"
      version = "~> 8.5"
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

provider "google" {
  project = var.project_id
  region  = var.region

  # Every resource of the cluster carries its name: the key billing reports group
  # by (docs/cost.md#labels). gcluster's own resources get the same set from the
  # blueprint's `labels` var.
  default_labels = {
    cluster     = var.deployment_name
    project     = "cesm-hpc"
    environment = var.environment
    managed-by  = "terraform"
  }
}

provider "google-beta" {
  project = var.project_id
  region  = var.region

  # Every resource of the cluster carries its name: the key billing reports group
  # by (docs/cost.md#labels). gcluster's own resources get the same set from the
  # blueprint's `labels` var.
  default_labels = {
    cluster     = var.deployment_name
    project     = "cesm-hpc"
    environment = var.environment
    managed-by  = "terraform"
  }
}

provider "random" {}
provider "local" {}

# -----------------------------------------------------------------------------
# Data Sources
# -----------------------------------------------------------------------------

data "google_project" "current" {
  project_id = var.project_id
}

data "google_compute_zones" "available" {
  region = var.region
}

# -----------------------------------------------------------------------------
# Variables
# -----------------------------------------------------------------------------

variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
}

variable "zone" {
  description = "GCP zone"
  type        = string
}

variable "environment" {
  description = "Environment name"
  type        = string
  default     = "prod"
}

variable "deployment_name" {
  description = "Deployment name"
  type        = string
}

variable "network_name" {
  description = "VPC network name"
  type        = string
}

variable "prefix" {
  description = "Org-naming prefix for {prefix}-* resource names. Supplied by climorc as TF_VAR_prefix (from CLIMORC_PREFIX), so it does not need restating in terraform.tfvars. Default 'myorg' is a placeholder — object-store buckets are globally unique, so a forgotten override fails safely rather than colliding with real data."
  type        = string
  default     = "myorg"
}

variable "gcs_data_bucket" {
  description = "GCS data bucket name. May use the {prefix} template (e.g. \"{prefix}-model-data-<code>\"), resolved against var.prefix — the same templating clusters.yaml and bucket-sync.yaml use, so the org name is never written here."
  type        = string
}

variable "service_account_name" {
  description = "Name of the cluster service account"
  type        = string
}

variable "workstation_service_account_name" {
  description = "Account ID for the analysis workstation service account"
  type        = string
}

variable "create_vpc" {
  description = "Create a new VPC (false = use existing VPC by name)"
  type        = bool
  default     = true
}

variable "existing_network_name" {
  description = "Existing VPC network name when create_vpc = false"
  type        = string
  default     = ""
}

variable "existing_subnet_prefix" {
  description = "Prefix of existing subnet names when create_vpc = false"
  type        = string
  default     = ""
}

# -----------------------------------------------------------------------------
# Cluster Module
# -----------------------------------------------------------------------------

# -----------------------------------------------------------------------------
# Composed {prefix}-* names — mirrors the AWS deployment root, so a bucket value
# can be written as "{prefix}-model-data-<code>" and never names the org.
# -----------------------------------------------------------------------------

locals {
  gcs_data_bucket = replace(var.gcs_data_bucket, "{prefix}", var.prefix)
}

module "cluster" {
  source                      = "../../modules/cluster"
  grant_storage_transfer_read = var.grant_storage_transfer_read
  manage_project_apis         = var.manage_project_apis
  isolated_readiness          = var.isolated_readiness

  project_id             = var.project_id
  region                 = var.region
  zone                   = var.zone
  environment            = var.environment
  deployment_name        = var.deployment_name
  network_name           = var.network_name
  create_vpc             = var.create_vpc
  existing_network_name  = var.existing_network_name
  existing_subnet_prefix = var.existing_subnet_prefix
  gcs_data_bucket        = local.gcs_data_bucket

  service_account_name             = var.service_account_name
  workstation_service_account_name = var.workstation_service_account_name
}

variable "isolated_readiness" {
  type        = bool
  default     = false
  description = "Opt-in readiness IAM; no workstation operation or private mods access."
}

variable "manage_project_apis" {
  type        = bool
  default     = true
  description = "Manage shared project APIs; false requires APIs already enabled."
}

variable "grant_storage_transfer_read" {
  type        = bool
  default     = true
  description = "Grant Storage Transfer agent access to the data bucket."
}
