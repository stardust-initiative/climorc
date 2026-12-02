# Project-level cost-monitoring deployment (deploy once per project).
#
# Cloud / cluster / per-resource spend is monitored NATIVELY (GCP Billing Reports +
# Budgets, grouped by the `cluster` label) — no billing pipeline here. This deploys
# only the Slurm per-job adapter (the one thing not native). Per-cluster budgets +
# epilog access are a separate deployment (deployments/<cluster>/).

# --- Slurm adapter (omit for non-Slurm clusters; add other adapters alongside) ---
module "slurm_jobs" {
  source           = "../../modules/slurm-jobs"
  project_id       = var.project_id
  dataset          = var.cost_dataset
  dataset_location = var.dataset_location
  labels           = var.labels
}
