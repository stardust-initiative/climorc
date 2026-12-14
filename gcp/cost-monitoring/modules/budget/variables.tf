variable "billing_account" {
  description = "GCP billing account ID (billing budgets are billing-account scoped)."
  type        = string
}

variable "project_id" {
  description = "Project the budget is scoped to."
  type        = string
}

variable "display_name" {
  description = "Budget display name."
  type        = string
}

variable "amount_usd" {
  description = "Monthly budget amount in USD."
  type        = number
}

variable "attribution_label" {
  description = "Resource label key that attributes spend to a unit (e.g. cluster)."
  type        = string
  default     = "cluster"
}

variable "attribution_value" {
  description = "Label value this budget tracks (e.g. cesm-<code><zone-letter>)."
  type        = string
}

variable "threshold_percents" {
  description = "Fractional thresholds that trigger alerts."
  type        = list(number)
  default     = [0.5, 0.9, 1.0]
}

variable "monitoring_notification_channels" {
  description = "Cloud Monitoring notification channel IDs to alert (email, etc.)."
  type        = list(string)
  default     = []
}
