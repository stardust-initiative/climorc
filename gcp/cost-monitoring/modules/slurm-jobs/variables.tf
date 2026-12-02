variable "project_id" {
  description = "GCP project for the cost dataset."
  type        = string
}

variable "dataset" {
  description = "BigQuery dataset for per-job cost records + price reference."
  type        = string
  default     = "cost_monitoring"
}

variable "dataset_location" {
  description = "BigQuery dataset location."
  type        = string
  default     = "US"
}

variable "labels" {
  description = "Labels applied to the dataset."
  type        = map(string)
  default     = {}
}
