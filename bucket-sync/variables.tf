variable "bucket_sync_file" {
  description = "Absolute path to bucket-sync.yaml. Empty resolves it beside this root (climorc passes the resolved path)."
  type        = string
  default     = ""
}

# =============================================================================
# Variables
# =============================================================================

# -----------------------------------------------------------------------------
# GCP
# -----------------------------------------------------------------------------

variable "prefix" {
  description = "Org-naming prefix for {prefix}-* bucket names (mirrors CLIMORC_PREFIX). Placeholder default; set to your org."
  type        = string
  default     = "myorg"
}

variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "gcs_data_bucket" {
  description = "Destination GCS bucket (EU). Empty composes it from the bucket-sync.yaml `dest_bucket` (with {prefix} resolved)."
  type        = string
  default     = ""
}

variable "aws_credentials_secret_id" {
  description = "Secret Manager secret name for AWS credentials JSON"
  type        = string
  default     = "cesm-s3-sync-aws-credentials"
}

# -----------------------------------------------------------------------------
# AWS
# -----------------------------------------------------------------------------

variable "aws_region" {
  description = "AWS region for the source S3 bucket. `climorc tf` fills it from clusters.yaml (the default AWS cluster's region)."
  type        = string
}

variable "aws_profile" {
  description = "AWS CLI profile for the S3 source account"
  type        = string
  default     = "myorg"
}

# -----------------------------------------------------------------------------
# Schedule
# -----------------------------------------------------------------------------

variable "schedule_hours" {
  description = "Sync interval in hours"
  type        = number
  default     = 3
}
