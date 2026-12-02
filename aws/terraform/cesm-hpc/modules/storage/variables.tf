variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
}

variable "aws_region" {
  description = "AWS region"
  type        = string
}

variable "account_id" {
  description = "AWS account ID"
  type        = string
}

variable "s3_data_bucket" {
  description = "S3 bucket name for CESM data"
  type        = string
}

variable "additional_tags" {
  description = "Additional tags to apply to all resources"
  type        = map(string)
  default     = {}
}

# -----------------------------------------------------------------------------
# Shared Resource Control
# -----------------------------------------------------------------------------

variable "create_storage" {
  description = "Create the S3 bucket and the init_cesm.sh bootstrap object. Set to false for deployments sharing storage with another environment."
  type        = bool
  default     = true
}

# -----------------------------------------------------------------------------
# Path Configuration (for locating the bootstrap script)
# -----------------------------------------------------------------------------

variable "scripts_s3_prefix" {
  description = "S3 key prefix for the uploaded init_cesm.sh bootstrap script"
  type        = string
  default     = "scripts/"
}

variable "repo_shared_scripts_dir" {
  description = "Path to repo-level shared/scripts/ directory (cloud-agnostic scripts)"
  type        = string
}
