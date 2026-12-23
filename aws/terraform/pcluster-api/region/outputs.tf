output "stack_name" {
  description = "The stack clusters in this region look up (pcluster_api_stack_name)."
  value       = aws_cloudformation_stack.pcluster_api.name
}

output "api_user_role_arn" {
  description = "The role ParallelCluster's Terraform provider assumes; clusters read it from the stack."
  value       = aws_cloudformation_stack.pcluster_api.outputs["ParallelClusterApiUserRole"]
}

output "api_invoke_url" {
  description = "The API's endpoint."
  value       = aws_cloudformation_stack.pcluster_api.outputs["ParallelClusterApiInvokeUrl"]
}
