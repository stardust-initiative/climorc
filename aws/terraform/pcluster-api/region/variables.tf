variable "aws_region" {
  description = "Region of the API stack (filled by climorc: one root per AWS cluster region)."
  type        = string
}

variable "aws_profile" {
  description = "AWS CLI profile (filled by climorc from your settings)."
  type        = string
  default     = ""
}

variable "pcluster_version" {
  description = "ParallelCluster version of the API. Must match the clusters' pcluster_version and the AMI's parallelcluster_version (tests check the three defaults agree)."
  type        = string
  default     = "3.14.1"
}

variable "stack_name" {
  description = "CloudFormation stack name. Clusters look the API up by this name (pcluster_api_stack_name)."
  type        = string
  default     = "ParallelClusterApi"
}

variable "enable_iam_admin_access" {
  description = "Let the API's Lambda create and change IAM roles itself. Off: climorc's cluster module creates the cluster's roles, so the API never needs IAM admin."
  type        = bool
  default     = false
}
