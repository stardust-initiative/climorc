variable "name" {
  description = "Budget name."
  type        = string
}

variable "amount_usd" {
  description = "Monthly budget amount in USD."
  type        = number
}

variable "attribution_label" {
  description = "Cost-allocation tag key attributing spend (default Cluster)."
  type        = string
  default     = "Cluster"
}

variable "attribution_value" {
  description = "Tag value this budget tracks (e.g. cesm-<code><zone-letter>-prod)."
  type        = string
}

variable "threshold_percents" {
  description = "Fractional thresholds that trigger alerts."
  type        = list(number)
  default     = [0.5, 0.9, 1.0]
}

variable "subscriber_emails" {
  description = "Emails to notify on threshold breach (no notifications if empty)."
  type        = list(string)
  default     = []
}
