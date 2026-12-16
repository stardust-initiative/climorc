# Per-cluster cost-monitoring deployment (deploy separately, after the cluster).
#
# A native budget for one already-deployed cluster, on its `cluster` label, with
# alerts. Rendered once per cluster in clusters.yaml (`climorc tf list`); climorc fills
# the cluster's identity, the rest comes from terraform/<root>/terraform.tfvars.
# Per-job cost is not here: it is the cluster's job records (docs/observability.md).

module "budget" {
  source                           = "../../modules/budget"
  billing_account                  = var.billing_account
  project_id                       = var.project_id
  display_name                     = "${var.cluster} cost"
  amount_usd                       = var.budget_amount_usd
  attribution_label                = var.attribution_label
  attribution_value                = var.cluster
  monitoring_notification_channels = var.monitoring_notification_channels
}
