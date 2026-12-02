output "gcs_data_bucket_name" {
  description = "Name of the CESM data GCS bucket"
  value       = google_storage_bucket.cesm_data.name
}

output "gcs_data_bucket_url" {
  description = "URL of the CESM data GCS bucket"
  value       = google_storage_bucket.cesm_data.url
}

output "gcs_input_path" {
  description = "GCS path for CESM input data"
  value       = "gs://${google_storage_bucket.cesm_data.name}/${var.input_prefix}/"
}

output "gcs_output_path" {
  description = "GCS path for CESM output archives"
  value       = "gs://${google_storage_bucket.cesm_data.name}/${var.output_runs_prefix}/"
}
