output "job_records_bucket" {
  description = "Log bucket holding the cluster's job records (query it in Logs Explorer / Log Analytics)"
  value       = google_logging_project_bucket_config.jobs.id
}
