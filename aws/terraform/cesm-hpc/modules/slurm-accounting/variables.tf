variable "name_prefix" {
  description = "Prefix for resource names (usually the cluster name)."
  type        = string
}

variable "vpc_id" {
  description = "VPC to place the DB security group in."
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnets for the DB subnet group."
  type        = list(string)
}

variable "allowed_cidr" {
  description = "CIDR allowed to reach MySQL 3306 (the cluster VPC CIDR)."
  type        = string
}

variable "db_username" {
  description = "Master username for the accounting DB."
  type        = string
  default     = "slurmadmin"
}

variable "instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "tags" {
  description = "Tags applied to created resources."
  type        = map(string)
  default     = {}
}

variable "db_subnet_cidr" {
  description = "CIDR for the dedicated 2nd-AZ DB subnet (unused range in the VPC)."
  type        = string
  default     = "10.0.20.0/24"
}

variable "db_subnet_az" {
  description = "AZ for the dedicated 2nd-AZ DB subnet (must differ from the private subnets' AZ). Empty: the region's first standard AZ other than the private subnet's."
  type        = string
  default     = ""
}

variable "private_route_table_id" {
  description = "Private route table to associate the DB subnet with."
  type        = string
}
