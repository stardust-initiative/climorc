variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "service_account_name" {
  description = "Name of the service account for cluster nodes"
  type        = string
  default     = "cesm-cluster"
}

variable "workstation_service_account_name" {
  description = "Account ID for the analysis workstation service account"
  type        = string
  default     = "cesm-analysis-workstation"
}

variable "api_services" {
  description = "List of API service resources (for depends_on ordering)"
  type        = any
  default     = []
}

variable "isolated_readiness" {
  type        = bool
  default     = false
  description = "Opt-in readiness IAM profile; switching an existing deployment requires reviewing IAM removals."
}
