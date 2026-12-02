output "network_name" {
  description = "VPC network name"
  value       = local.network_name
}

output "network_id" {
  description = "VPC network ID"
  value       = local.network_id
}

output "network_self_link" {
  description = "VPC network self link"
  value       = local.network_self_link
}

output "controller_subnet_name" {
  description = "Controller subnet name"
  value       = local.controller_subnet_name
}

output "controller_subnet_id" {
  description = "Controller subnet ID"
  value       = local.controller_subnet_id
}

output "compute_subnet_name" {
  description = "Compute subnet name"
  value       = local.compute_subnet_name
}

output "compute_subnet_id" {
  description = "Compute subnet ID"
  value       = local.compute_subnet_id
}

output "storage_subnet_name" {
  description = "Storage subnet name"
  value       = local.storage_subnet_name
}

output "storage_subnet_id" {
  description = "Storage subnet ID"
  value       = local.storage_subnet_id
}

output "router_name" {
  description = "Cloud Router name"
  value       = var.create_vpc && var.enable_cloud_nat ? google_compute_router.main[0].name : null
}

output "nat_name" {
  description = "Cloud NAT name"
  value       = var.create_vpc && var.enable_cloud_nat ? google_compute_router_nat.main[0].name : null
}

output "private_service_connection_name" {
  description = "Private service connection peering name (for managed storage)"
  value       = var.create_vpc ? google_service_networking_connection.private_services[0].peering : null
}
