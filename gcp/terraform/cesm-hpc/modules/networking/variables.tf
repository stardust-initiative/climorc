variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
}

variable "deployment_name" {
  description = "Deployment name used for resource naming"
  type        = string
}

variable "network_name" {
  description = "Name of the VPC network"
  type        = string
}

variable "controller_subnet_cidr" {
  description = "CIDR block for controller subnet"
  type        = string
}

variable "compute_subnet_cidr" {
  description = "CIDR block for compute nodes subnet"
  type        = string
}

variable "storage_subnet_cidr" {
  description = "CIDR block for storage subnet"
  type        = string
}

variable "enable_cloud_nat" {
  description = "Enable Cloud NAT for private subnet internet access"
  type        = bool
  default     = true
}

variable "api_services" {
  description = "List of API service resources (for depends_on ordering)"
  type        = any
  default     = []
}

variable "create_vpc" {
  description = "Whether to create a new VPC or use an existing one"
  type        = bool
  default     = true
}

variable "existing_network_name" {
  description = "Name of an existing VPC network to use when create_vpc is false"
  type        = string
  default     = ""
}

variable "existing_subnet_prefix" {
  description = "Prefix for existing subnet names when create_vpc is false (subnets looked up as <prefix>-controller-subnet, <prefix>-compute-subnet, <prefix>-storage-subnet)"
  type        = string
  default     = ""
}
