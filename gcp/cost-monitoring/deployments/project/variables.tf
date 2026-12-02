variable "project_id" {
  description = "GCP project."
  type        = string
}

variable "cost_dataset" {
  description = "Dataset for per-job cost records + price reference (Slurm adapter)."
  type        = string
  default     = "cost_monitoring"
}

variable "attribution_label" {
  description = <<-EOT
    Resource label key that attributes cloud spend to a unit (the dimension the
    budget and billing↔per-job reconciliation group by). Defaults to "cluster";
    set to "team", "project", "environment", etc. for non-cluster attribution.
    Your workloads must carry this label. Consumed by the budget + reconciliation.
  EOT
  type        = string
  default     = "cluster"
}

variable "dataset_location" {
  description = "BigQuery location for both datasets."
  type        = string
  default     = "US"
}

variable "labels" {
  description = "Labels applied to created datasets."
  type        = map(string)
  default     = {}
}
