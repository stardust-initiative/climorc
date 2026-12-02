variable "aws_region" {
  description = "AWS region."
  type        = string
}

variable "aws_profile" {
  description = "AWS CLI profile."
  type        = string
  default     = ""
}

variable "name_prefix" {
  description = "Prefix for created resource names."
  type        = string
  default     = "cost-monitoring"
}

variable "data_bucket" {
  description = "Globally-unique S3 bucket for the per-job store."
  type        = string
}

variable "glue_database" {
  description = "Glue database for the Athena per-job tables/view."
  type        = string
  default     = "cost_monitoring"
}

variable "tags" {
  description = "Tags applied to created resources."
  type        = map(string)
  default     = {}
}
