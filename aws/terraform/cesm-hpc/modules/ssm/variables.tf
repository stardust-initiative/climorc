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

variable "ssm_document_name" {
  description = "Name for the SSM Session Manager preferences document"
  type        = string
  default     = "SSM-SessionManagerRunShell"
}

variable "ssh_user" {
  description = "Default shell user for SSM sessions"
  type        = string
  default     = "ubuntu"
}

variable "create_ssm_document" {
  description = "Create the SSM Session Manager preferences document. Set to false for deployments sharing the account-level SSM document with another environment."
  type        = bool
  default     = true
}

variable "additional_tags" {
  description = "Additional tags to apply to all resources"
  type        = map(string)
  default     = {}
}
