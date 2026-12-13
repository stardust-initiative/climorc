variable "aws_region" {
  description = "AWS region."
  type        = string
}

variable "aws_profile" {
  description = "AWS CLI profile."
  type        = string
  default     = ""
}

variable "cluster" {
  description = "Cluster name — attribution value + budget tag value (filled by climorc from clusters.yaml)."
  type        = string
}

variable "attribution_label" {
  description = "Cost-allocation tag key (default Cluster)."
  type        = string
  default     = "Cluster"
}

variable "budget_amount_usd" {
  description = "Monthly budget for this cluster (USD)."
  type        = number
  default     = 5000
}

variable "subscriber_emails" {
  description = "Emails for budget alerts."
  type        = list(string)
  default     = []
}

variable "cluster_node_role" {
  description = "IAM role name of the cluster's nodes (epilog runs there)."
  type        = string
}

variable "epilog_write_policy_arn" {
  description = "epilog_write policy ARN from the account deployment (slurm-jobs module output)."
  type        = string
}
