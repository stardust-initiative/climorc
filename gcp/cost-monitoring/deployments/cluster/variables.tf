variable "project_id" {
  description = "GCP project."
  type        = string
}

variable "billing_account" {
  description = "GCP billing account ID."
  type        = string
}

variable "cluster" {
  description = "Cluster name — the attribution value + budget label (filled by climorc from clusters.yaml)."
  type        = string
}

variable "attribution_label" {
  description = "Resource label key attributing spend (default cluster)."
  type        = string
  default     = "cluster"
}



variable "budget_amount_usd" {
  description = "Monthly budget for this cluster (USD)."
  type        = number
  default     = 5000
}

variable "monitoring_notification_channels" {
  description = "Cloud Monitoring notification channel IDs for budget alerts."
  type        = list(string)
  default     = []
}
