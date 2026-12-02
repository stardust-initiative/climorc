variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "manage_project_apis" {
  type        = bool
  default     = true
  description = "False requires pre-enabled project APIs."
}
