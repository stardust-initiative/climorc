output "data_bucket" {
  value = aws_s3_bucket.cost.id
}

output "glue_database" {
  value = aws_glue_catalog_database.cost.name
}

output "athena_workgroup" {
  value = aws_athena_workgroup.cost.name
}

output "per_job_s3_uri" {
  description = "S3 URI the epilog writes per-job records to (COST_S3_URI)."
  value       = "s3://${var.data_bucket}/${var.per_job_prefix}/"
}

output "prices_s3_uri" {
  description = "S3 URI to upload instance_prices.csv to."
  value       = "s3://${var.data_bucket}/${var.prices_prefix}/"
}

output "epilog_write_policy_arn" {
  description = "Attach to a cluster's node role so the epilog can write per-job records."
  value       = aws_iam_policy.epilog_write.arn
}
