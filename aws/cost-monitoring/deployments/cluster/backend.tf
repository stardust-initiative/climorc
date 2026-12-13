# Partial backend configuration, rendered once per cluster.
#
# This directory is a template: `climorc tf list` shows one `aws-cost-<alias>` root per
# AWS cluster in clusters.yaml. At render time climorc writes climorc.backend.hcl with
# `prefix = "aws/cost-monitoring/<alias>"`, and `climorc tf init/plan/apply` passes it
# together with the state bucket from your settings ({prefix}-tfstate, or
# CLIMORC_TF_STATE_BUCKET). Each cluster gets its own state.
#
# By hand:
#
#     terraform -chdir=<rendered dir> init \
#       -backend-config=bucket=<your-tfstate-bucket> -backend-config=climorc.backend.hcl
terraform {
  backend "gcs" {}
}
