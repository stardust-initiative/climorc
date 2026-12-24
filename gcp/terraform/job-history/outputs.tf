output "datasets" {
  description = "Location => dataset holding jobs, job_attempts and node_events."
  value       = { for loc, ds in local.datasets : loc => "${var.project_id}.${ds}" }
}

output "sources" {
  description = "Cluster => where its rows are read from."
  value       = { for name, c in var.clusters : name => "gs://${c.bucket}/slurm/cluster=${name}/" }
}
