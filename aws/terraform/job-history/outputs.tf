output "database" {
  description = "Glue database of the job-history tables (jobs, job_attempts, node_events)."
  value       = aws_glue_catalog_database.this.name
}

output "workgroup" {
  description = "Athena workgroup to query them with: aws athena start-query-execution --work-group <this>."
  value       = aws_athena_workgroup.this.name
}

output "partitions" {
  description = "Cluster => where its tables read from."
  value       = { for k, c in var.clusters : k => "s3://${c.bucket}/slurm/cluster=${k}/" }
}
