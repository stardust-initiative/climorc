variable "project_id" {
  description = "Project of the BigQuery datasets (filled by climorc from clusters.yaml)."
  type        = string
}

variable "clusters" {
  description = "Cluster name => its data bucket and region, for every GCP cluster in clusters.yaml (filled by climorc)."
  type        = map(object({ bucket = string, region = string }))

  validation {
    condition     = length(var.clusters) > 0
    error_message = "No GCP cluster in clusters.yaml: there is no job history to query."
  }
}

variable "dataset_prefix" {
  description = "Datasets are <prefix>_<location>, e.g. climorc_job_history_eu."
  type        = string
  default     = "climorc_job_history"
}
