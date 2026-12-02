output "cesm_init_script_s3_url" {
  description = "S3 URL for the CESM init script"
  value       = "s3://${local.s3_bucket_name}/${var.scripts_s3_prefix}init_cesm.sh"
}

output "s3_data_bucket_name" {
  description = "Name of the CESM data S3 bucket"
  value       = local.s3_bucket_name
}

output "s3_data_bucket_arn" {
  description = "ARN of the CESM data S3 bucket"
  value       = local.s3_bucket_arn
}

output "fsx_backup_path" {
  description = "S3 path for FSx backups"
  value       = "s3://${local.s3_bucket_name}/fsx-backup/"
}
