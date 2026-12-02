output "cluster_service_account_email" {
  description = "Email of the cluster service account"
  value       = google_service_account.cluster.email
}

output "cluster_service_account_id" {
  description = "Unique ID of the cluster service account"
  value       = google_service_account.cluster.unique_id
}

output "analysis_workstation_service_account_email" {
  description = "Email of the analysis workstation service account"
  value       = google_service_account.analysis_workstation.email
}
