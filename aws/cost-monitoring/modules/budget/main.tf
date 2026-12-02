# Budget module (per attribution unit) — GENERIC base, cluster-type-agnostic.
#
# A native AWS Budget filtered by the cost-allocation tag var.attribution_label =
# var.attribution_value (e.g. Cluster=cesm-eun1b-prod). Threshold alerts email the
# given subscribers. The tag must be activated in the Billing console.

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0"
    }
  }
}

resource "aws_budgets_budget" "this" {
  name         = var.name
  budget_type  = "COST"
  limit_amount = tostring(var.amount_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:${var.attribution_label}$${var.attribution_value}"]
  }

  dynamic "notification" {
    for_each = length(var.subscriber_emails) > 0 ? var.threshold_percents : []
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value * 100
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = var.subscriber_emails
    }
  }
}
