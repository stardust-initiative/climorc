variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
}

variable "aws_region" {
  description = "AWS region"
  type        = string
}

variable "account_id" {
  description = "AWS account ID"
  type        = string
}

variable "s3_data_bucket" {
  description = "S3 bucket name for CESM data"
  type        = string
}

variable "s3_input_bucket" {
  description = "Optional shared S3 bucket the cluster reads CESM input from (read-only). Empty disables the grant; set to the input master (e.g. the org input bucket) for clusters whose own data bucket is separate (dev)."
  type        = string
  default     = ""
}

variable "ssm_kms_key_arn" {
  description = "ARN of the SSM session KMS key"
  type        = string
}

variable "ssm_log_group_arn" {
  description = "ARN of the SSM session CloudWatch log group"
  type        = string
}

variable "secret_names" {
  description = "List of Secrets Manager secret names the head node can access"
  type        = list(string)
}

variable "analysis_workstation_role_name" {
  description = "Name for the analysis workstation IAM role and instance profile"
  type        = string
  default     = "ParallelClusterS3Access"
}

variable "ssm_parameter_prefix" {
  description = "SSM parameter path prefix the head node can read"
  type        = string
  default     = "parallelcluster"
}

variable "additional_ssm_kms_key_arns" {
  description = "Additional KMS key ARNs for SSM session encryption (e.g., shared SSM document's KMS key)"
  type        = list(string)
  default     = []
}

variable "additional_ssm_log_group_arns" {
  description = "Additional CloudWatch log group ARNs for SSM session logging"
  type        = list(string)
  default     = []
}

variable "additional_tags" {
  description = "Additional tags to apply to all resources"
  type        = map(string)
  default     = {}
}
