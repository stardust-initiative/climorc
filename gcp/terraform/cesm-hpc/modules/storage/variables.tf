variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
}

variable "gcs_data_bucket" {
  description = "GCS bucket name for CESM data"
  type        = string
}

variable "additional_labels" {
  description = "Additional labels to apply to buckets"
  type        = map(string)
  default     = {}
}

variable "cluster_service_account_email" {
  description = "Email of the cluster service account (for bucket IAM)"
  type        = string
}

variable "workstation_service_account_email" {
  description = "Email of the analysis workstation service account (for bucket IAM)"
  type        = string
}

variable "input_prefix" {
  description = "GCS prefix for input data folder"
  type        = string
  default     = "input"
}

variable "output_runs_prefix" {
  description = "GCS prefix for output runs folder"
  type        = string
  default     = "output/runs"
}

variable "api_services" {
  description = "List of API service resources (for depends_on ordering)"
  type        = any
  default     = []
}

variable "grant_storage_transfer_read" {
  description = <<-EOD
    Grant the project's Storage Transfer Service agent read access
    (objectViewer + legacyBucketReader) on this data bucket. Co-locating the
    grant with the bucket lifecycle means a recreated bucket is born with it,
    so the cross-region/cloud bucket-sync (bucket-sync/) never loses access
    when a data bucket is recreated. (issue #93)
    EOD
  type        = bool
  default     = true
}
