# Partial backend configuration, rendered once per AWS region.
#
# This directory is a template: `climorc tf list` shows one `aws-pcluster-api-<region>`
# root per region that has an AWS cluster in clusters.yaml. At render time climorc
# writes climorc.backend.hcl with `key = "aws/pcluster-api/<region>/terraform.tfstate"`,
# and `climorc tf init/plan/apply` adds the state bucket, its region and the profile
# from your settings. Each region gets its own state.
terraform {
  backend "s3" {
    encrypt = true
  }
}
