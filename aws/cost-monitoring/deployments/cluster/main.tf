# Per-cluster cost-monitoring deployment (deploy separately, after the cluster).
#
# Attaches cost monitoring to one already-deployed cluster: a native budget for it,
# and (Slurm adapter) the epilog-write policy attached to its node role so the epilog
# can write per-job records to S3. Rendered once per cluster in clusters.yaml (`climorc tf list`); climorc fills
# the cluster's identity, the rest comes from terraform/<root>/terraform.tfvars.

module "budget" {
  source            = "../../modules/budget"
  name              = "${var.cluster}-cost"
  amount_usd        = var.budget_amount_usd
  attribution_label = var.attribution_label
  attribution_value = var.cluster
  subscriber_emails = var.subscriber_emails
}

# Slurm adapter: let this cluster's node role write per-job records to S3.
resource "aws_iam_role_policy_attachment" "epilog_writer" {
  role       = var.cluster_node_role
  policy_arn = var.epilog_write_policy_arn
}
