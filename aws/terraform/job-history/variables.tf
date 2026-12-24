variable "aws_region" {
  description = "Region of the Glue catalog and Athena workgroup (filled by climorc: the default AWS cluster's region). Athena reads data buckets in any region."
  type        = string
}

variable "aws_profile" {
  description = "AWS CLI profile (filled by climorc from your settings)."
  type        = string
  default     = ""
}

variable "clusters" {
  description = "Cluster name => its data bucket, for every AWS cluster in clusters.yaml (filled by climorc). One table partition each."
  type        = map(object({ bucket = string }))

  validation {
    condition     = length(var.clusters) > 0
    error_message = "No AWS cluster in clusters.yaml: there is no job history to query."
  }
}

variable "database_name" {
  description = "Glue database holding the job-history tables."
  type        = string
  default     = "climorc_job_history"
}

variable "results_expiry_days" {
  description = "Days Athena query results are kept in the results bucket."
  type        = number
  default     = 7
}

variable "bytes_scanned_cutoff" {
  description = "Largest scan one query may make (bytes), a guard against a runaway query. The whole history is a few MB per cluster per year."
  type        = number
  default     = 10737418240
}
