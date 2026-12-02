output "kms_key_arn" {
  description = "ARN of the SSM session KMS key"
  value       = aws_kms_key.ssm_session.arn
}

output "kms_key_id" {
  description = "ID of the SSM session KMS key"
  value       = aws_kms_key.ssm_session.key_id
}

output "log_group_arn" {
  description = "ARN of the SSM session CloudWatch log group"
  value       = aws_cloudwatch_log_group.ssm_sessions.arn
}

output "log_group_name" {
  description = "Name of the SSM session CloudWatch log group"
  value       = aws_cloudwatch_log_group.ssm_sessions.name
}
