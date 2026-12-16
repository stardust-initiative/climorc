variable "cluster_name" {
  description = "Cluster name: the workspace alias, log-group path and `Cluster` tag value"
  type        = string
}

variable "log_retention_days" {
  description = "Retention of the CESM log group (events, errors, timing, build logs)"
  type        = number
  default     = 30
}

variable "job_record_retention_days" {
  description = "Retention of the job-record log group (~1 KB per Slurm job)"
  type        = number
  default     = 400
}

variable "tags" {
  description = "Tags for every resource"
  type        = map(string)
  default     = {}
}
