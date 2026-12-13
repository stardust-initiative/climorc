# Per-cluster cost-monitoring deployment (deploy separately, after the cluster).
#
# Attaches cost monitoring to one already-deployed cluster: a native budget for it,
# and (Slurm adapter) write access for its controller SA to the per-job dataset so
# the epilog can insert rows. Rendered once per cluster in clusters.yaml (`climorc tf list`); climorc fills
# the cluster's identity, the rest comes from terraform/<root>/terraform.tfvars.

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

# Slurm adapter: let this cluster's controller SA write per-job records to BigQuery.
resource "google_bigquery_dataset_iam_member" "epilog_writer" {
  project    = var.project_id
  dataset_id = var.cost_dataset
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${var.controller_service_account}"
}
