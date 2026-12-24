# Partial backend configuration. climorc renders this root as `aws-job-history`
# with `key = "aws/job-history/terraform.tfstate"`; `climorc tf init/plan/apply`
# adds the state bucket, its region and the profile from your settings.
terraform {
  backend "s3" {
    encrypt = true
  }
}
