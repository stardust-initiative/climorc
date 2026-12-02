# Account-level cost-monitoring deployment (deploy once per account).
#
# Cloud / cluster / per-resource spend is native (Cost Explorer + Budgets, grouped by
# the `Cluster` tag) — see docs/native-cost-guide.md. This deploys only the Slurm
# per-job adapter (self-contained S3 + Glue/Athena). Per-cluster budgets + attaching
# the epilog policy are a separate deployment (deployments/<cluster>/).

module "slurm_jobs" {
  source        = "../../modules/slurm-jobs"
  name_prefix   = var.name_prefix
  data_bucket   = var.data_bucket
  glue_database = var.glue_database
  tags          = var.tags
}
