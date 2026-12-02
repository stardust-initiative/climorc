output "dataset" {
  description = "Per-job cost dataset id."
  value       = google_bigquery_dataset.cost.dataset_id
}

output "job_costs_table" {
  description = "Fully-qualified job_costs table the epilog writes to."
  value       = local.job_costs_fqn
}

output "instance_prices_table" {
  description = "Fully-qualified instance_prices table to load the price seed into."
  value       = local.prices_fqn
}
