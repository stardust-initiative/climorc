variable "project_id" {
  description = "GCP project the cluster (and its logs) live in"
  type        = string
}

variable "cluster_name" {
  description = "Cluster name: the `cluster` label on every signal and billed resource"
  type        = string
}

variable "job_record_retention_days" {
  description = "Retention of the job-record log bucket (~1 KB per Slurm job)"
  type        = number
  default     = 400
}
