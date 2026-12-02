output "head_node_security_group_id" {
  description = "Head node security group ID"
  value       = aws_security_group.head_node.id
}

output "compute_node_security_group_id" {
  description = "Compute node security group ID"
  value       = aws_security_group.compute_node.id
}

output "fsx_security_group_id" {
  description = "FSx security group ID"
  value       = aws_security_group.fsx.id
}
