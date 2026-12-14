variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "regions" {
  description = "Regions where workstations need Cloud NAT for internet access. `climorc tf` fills it from clusters.yaml (every region a GCP cluster is in)."
  type        = list(string)
}
