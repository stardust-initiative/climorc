variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "deployment_name" {
  description = "Deployment name used for resource naming"
  type        = string
}

variable "network_name" {
  description = "VPC network name"
  type        = string
}

variable "vpc_cidr" {
  description = "VPC CIDR covering all subnets"
  type        = string
  default     = "10.0.0.0/16"
}
