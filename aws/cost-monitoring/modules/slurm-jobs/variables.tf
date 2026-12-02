variable "name_prefix" {
  description = "Prefix for created resource names (Athena workgroup, IAM, named query)."
  type        = string
  default     = "cost-monitoring"
}

variable "data_bucket" {
  description = "Globally-unique S3 bucket for per-job records, prices, and Athena results."
  type        = string
}

variable "glue_database" {
  description = "Glue catalog database for the Athena per-job tables/view."
  type        = string
  default     = "cost_monitoring"
}

variable "athena_results_prefix" {
  description = "S3 prefix for Athena query results."
  type        = string
  default     = "athena-results"
}

variable "per_job_prefix" {
  description = "S3 prefix the epilog writes per-job JSON records to."
  type        = string
  default     = "per-job"
}

variable "prices_prefix" {
  description = "S3 prefix holding instance_prices.csv."
  type        = string
  default     = "instance_prices"
}

variable "tags" {
  description = "Tags applied to created resources."
  type        = map(string)
  default     = {}
}
