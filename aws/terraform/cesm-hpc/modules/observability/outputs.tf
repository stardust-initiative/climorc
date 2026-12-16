output "collector_policy_arn" {
  description = "IAM policy the head node needs to ship logs and metrics"
  value       = aws_iam_policy.collector.arn
}

output "prometheus_workspace_id" {
  description = "Managed Prometheus workspace ID"
  value       = aws_prometheus_workspace.this.id
}

output "prometheus_query_url" {
  description = "Managed Prometheus query endpoint (a Grafana datasource URL)"
  value       = "${aws_prometheus_workspace.this.prometheus_endpoint}api/v1/query"
}

output "log_groups" {
  description = "CloudWatch log groups the collector writes"
  value       = { cesm = aws_cloudwatch_log_group.cesm.name, jobs = aws_cloudwatch_log_group.jobs.name }
}
