output "analysis_workstation_instance_profile_name" {
  description = "Name of the analysis workstation instance profile"
  value       = aws_iam_instance_profile.analysis_workstation.name
}

output "cesm_s3_access_policy_arn" {
  description = "ARN of the CESM S3 access policy"
  value       = aws_iam_policy.cesm_s3_access.arn
}

output "fsx_management_policy_arn" {
  description = "ARN of the FSx management policy"
  value       = aws_iam_policy.fsx_management.arn
}

output "head_node_additional_policy_arn" {
  description = "ARN of the head node additional policy"
  value       = aws_iam_policy.head_node_additional.arn
}
