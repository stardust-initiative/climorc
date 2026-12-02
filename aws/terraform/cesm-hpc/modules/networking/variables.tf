variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
}

variable "aws_region" {
  description = "AWS region"
  type        = string
}

variable "create_vpc" {
  description = "Whether to create a new VPC. Set to false to use an existing VPC looked up by name tag."
  type        = bool
  default     = true
}

variable "existing_vpc_name" {
  description = "Name tag of an existing VPC to use when create_vpc is false"
  type        = string
  default     = ""
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets (head node)"
  type        = list(string)
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for private subnets (compute nodes)"
  type        = list(string)
}

variable "enable_nat_gateway" {
  description = "Enable NAT Gateway for private subnet internet access"
  type        = bool
  default     = true
}

variable "single_nat_gateway" {
  description = "Use a single NAT Gateway (cost savings) vs one per AZ (high availability)"
  type        = bool
  default     = true
}

variable "compute_availability_zone" {
  description = "Availability zone for compute nodes (must support HPC instance types)"
  type        = string
}

variable "availability_zone_names" {
  description = "List of available AZ names"
  type        = list(string)
}

variable "additional_tags" {
  description = "Additional tags to apply to all resources"
  type        = map(string)
  default     = {}
}
