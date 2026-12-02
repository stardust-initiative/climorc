output "vpc_id" {
  description = "VPC ID"
  value       = local.vpc_id
}

output "public_subnet_ids" {
  description = "List of public subnet IDs"
  value       = local.public_subnet_ids
}

output "private_subnet_ids" {
  description = "List of private subnet IDs"
  value       = local.private_subnet_ids
}

output "public_subnet_id" {
  description = "First public subnet ID (for head node)"
  value       = local.public_subnet_id
}

output "private_subnet_id" {
  description = "First private subnet ID (for compute nodes)"
  value       = local.private_subnet_id
}

output "nat_gateway_ips" {
  description = "NAT Gateway Elastic IPs"
  value       = local.nat_gateway_ips
}

output "public_route_table_id" {
  description = "Public route table ID"
  value       = var.create_vpc ? aws_route_table.public[0].id : null
}

output "private_route_table_ids" {
  description = "Private route table IDs"
  value       = var.create_vpc ? aws_route_table.private[*].id : []
}
