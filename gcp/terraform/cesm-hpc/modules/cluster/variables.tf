# =============================================================================
# Terraform Variables — Cluster Module
# =============================================================================
# This file defines all configurable variables for the CESM HPC cluster module.
# =============================================================================

# -----------------------------------------------------------------------------
# General Settings
# -----------------------------------------------------------------------------

variable "project_id" {
  description = "GCP project ID"
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "Project ID must be 6-30 characters, start with a letter, and contain only lowercase letters, numbers, and hyphens."
  }
}

variable "region" {
  description = "GCP region to deploy resources"
  type        = string
}

variable "zone" {
  description = "GCP zone to deploy resources (must be in the selected region)"
  type        = string
}

variable "environment" {
  description = "Environment name (e.g., dev, staging, prod)"
  type        = string
  default     = "dev"
}

variable "deployment_name" {
  description = "Deployment name used for resource naming"
  type        = string
  default     = "cesm-cluster"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,38}[a-z0-9]$", var.deployment_name))
    error_message = "Deployment name must be 2-40 characters, start with a letter, and contain only lowercase letters, numbers, and hyphens."
  }
}

# -----------------------------------------------------------------------------
# Networking
# -----------------------------------------------------------------------------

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
  description = "Prefix of existing subnet names when create_vpc = false (e.g. 'cesm-<code><zone>')"
  type        = string
  default     = ""
}

variable "network_name" {
  description = "Name of the VPC network"
  type        = string
  default     = "cesm-vpc"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "controller_subnet_cidr" {
  description = "CIDR block for controller subnet"
  type        = string
  default     = "10.0.1.0/24"
}

variable "compute_subnet_cidr" {
  description = "CIDR block for compute nodes subnet"
  type        = string
  default     = "10.0.2.0/24"
}

variable "storage_subnet_cidr" {
  description = "CIDR block for storage subnet"
  type        = string
  default     = "10.0.3.0/24"
}

variable "enable_cloud_nat" {
  description = "Enable Cloud NAT for private subnet internet access"
  type        = bool
  default     = true
}

# -----------------------------------------------------------------------------
# Controller Node Configuration
# -----------------------------------------------------------------------------

variable "controller_machine_type" {
  description = "Machine type for the Slurm controller node"
  type        = string
  default     = "c3-standard-8"
}

variable "controller_disk_size_gb" {
  description = "Boot disk size in GB for controller node"
  type        = number
  default     = 100
}

# -----------------------------------------------------------------------------
# Compute Node Configuration
# -----------------------------------------------------------------------------

variable "compute_min_count" {
  description = "Minimum number of compute nodes (set to 0 for cost savings)"
  type        = number
  default     = 0
}

variable "compute_max_count" {
  description = "Maximum number of compute nodes"
  type        = number
  default     = 50
}

variable "compute_disk_size_gb" {
  description = "Boot disk size in GB for compute nodes"
  type        = number
  default     = 50
}

# -----------------------------------------------------------------------------
# Custom Image
# -----------------------------------------------------------------------------

variable "cesm_image_family" {
  description = "Custom CESM image family built with Packer"
  type        = string
  default     = "cesm-slurm"
}

variable "cesm_image_project" {
  description = "Project containing the CESM custom image (defaults to current project)"
  type        = string
  default     = ""
}

# -----------------------------------------------------------------------------
# Shared Storage Configuration
# -----------------------------------------------------------------------------

variable "shared_storage_capacity_gib" {
  description = "Shared storage capacity in GiB (Managed Lustre minimum depends on tier: 9000 GiB at 1000 MB/s/TiB tier)"
  type        = number
  default     = 9000
}

variable "shared_storage_mount_path" {
  description = "Mount path for shared storage on cluster nodes"
  type        = string
  default     = "/shared"
}

# -----------------------------------------------------------------------------
# GCS Bucket Configuration
# -----------------------------------------------------------------------------

variable "gcs_data_bucket" {
  description = "GCS bucket name for CESM data (will be created by Terraform)"
  type        = string
  default     = ""
}

# -----------------------------------------------------------------------------
# IAM Configuration
# -----------------------------------------------------------------------------

variable "service_account_name" {
  description = "Name of the service account for cluster nodes"
  type        = string
  default     = "cesm-cluster"
}

variable "workstation_service_account_name" {
  description = "Account ID for the analysis workstation service account"
  type        = string
  default     = "cesm-analysis-workstation"
}

# -----------------------------------------------------------------------------
# Labels
# -----------------------------------------------------------------------------

variable "additional_labels" {
  description = "Additional labels to apply to all resources"
  type        = map(string)
  default     = {}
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
