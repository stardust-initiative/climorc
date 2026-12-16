# =============================================================================
# Observability — where the head node's collector sends the cluster's signals
# =============================================================================
# Each cluster ships into its own account, with the head node's role (no keys):
#   - Amazon Managed Prometheus workspace, aliased with the cluster name
#     (Slurm exporter + head-node host metrics)
#   - CloudWatch log group /climorc/<cluster>/cesm   (CESM events, errors, timing)
#   - CloudWatch log group /climorc/<cluster>/jobs   (one record per Slurm job)
# Syslog and the Slurm daemons' logs already go to ParallelCluster's own log group.
# What is emitted, and its labels, is docs/observability.md.
#
# Cost does not grow with the number of jobs: metrics carry no job id, the CESM
# group keeps 30 days, and a job record is ~1 KB.
# =============================================================================

terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = ">= 5.0" }
  }
}

resource "aws_prometheus_workspace" "this" {
  alias = var.cluster_name
  tags  = var.tags
}

resource "aws_cloudwatch_log_group" "cesm" {
  name              = "/climorc/${var.cluster_name}/cesm"
  retention_in_days = var.log_retention_days
  tags              = var.tags
}

resource "aws_cloudwatch_log_group" "jobs" {
  name              = "/climorc/${var.cluster_name}/jobs"
  retention_in_days = var.job_record_retention_days
  tags              = var.tags
}

resource "aws_iam_policy" "collector" {
  name        = "${var.cluster_name}-observability"
  description = "Lets the head node's collector write the cluster's logs and metrics"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "WriteLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
        Resource = [for g in [aws_cloudwatch_log_group.cesm, aws_cloudwatch_log_group.jobs] : "${g.arn}:*"]
      },
      {
        Sid      = "WriteMetrics"
        Effect   = "Allow"
        Action   = ["aps:RemoteWrite"]
        Resource = aws_prometheus_workspace.this.arn
      },
      {
        # Ansible finds the workspace by its alias, from the head node.
        Sid      = "FindWorkspace"
        Effect   = "Allow"
        Action   = ["aps:ListWorkspaces"]
        Resource = "*"
      },
    ]
  })

  tags = var.tags
}
