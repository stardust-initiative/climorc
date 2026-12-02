# Budget module (per attribution unit) — GENERIC base, cluster-type-agnostic.
#
# A native GCP billing budget filtered by var.attribution_label = var.attribution_value
# (e.g. cluster=cesm-euw4b, or team=…, project=…). Threshold alerts go to the given
# monitoring notification channels (create those out-of-band, e.g. email channels).

terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 5.0"
    }
  }
}

data "google_project" "this" {
  project_id = var.project_id
}

resource "google_billing_budget" "this" {
  billing_account = var.billing_account
  display_name    = var.display_name

  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
    labels = {
      (var.attribution_label) = var.attribution_value
    }
  }

  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.amount_usd)
    }
  }

  dynamic "threshold_rules" {
    for_each = var.threshold_percents
    content {
      threshold_percent = threshold_rules.value
    }
  }

  all_updates_rule {
    monitoring_notification_channels = var.monitoring_notification_channels
    disable_default_iam_recipients   = length(var.monitoring_notification_channels) > 0
    schema_version                   = "1.0"
  }
}
