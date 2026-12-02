variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "regions" {
  description = "Regions where workstations need Cloud NAT for internet access"
  type        = list(string)
  default     = ["us-central1", "europe-west4"]
}
