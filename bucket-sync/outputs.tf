# =============================================================================
# Outputs
# =============================================================================

output "aws_sync_job_names" {
  description = "Storage Transfer Service job names for AWS S3 → GCS EU syncs"
  value       = { for k, v in google_storage_transfer_job.aws : k => v.name }
}

output "gcs_sync_job_names" {
  description = "Storage Transfer Service job names for GCS → GCS EU syncs"
  value       = { for k, v in google_storage_transfer_job.gcs : k => v.name }
}

output "aws_credentials_secret_id" {
  description = "Secret Manager secret ID holding the AWS credentials"
  value       = google_secret_manager_secret.aws_credentials.secret_id
}

output "aws_iam_user" {
  description = "AWS IAM user created for S3 read access"
  value       = aws_iam_user.s3_sync_reader.name
}
