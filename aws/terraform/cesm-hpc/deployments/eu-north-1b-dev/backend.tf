# Partial backend configuration.
#
# The state bucket (and, on AWS, the credential profile) are org-specific, so they
# are NOT committed here. `climorc {aws,gcp} cluster deploy/destroy` derives them
# from your settings ({prefix}-tfstate, or CLIMORC_TF_STATE_BUCKET) and passes
# `-backend-config=bucket=...` at init — nothing to create.
#
# Initializing this root by hand:
#
#     terraform -chdir=<this dir> init -backend-config=bucket=<your-tfstate-bucket>
#
# To pin an override for this root only, drop a gitignored `backend.hcl` beside
# this file (see backend.hcl.example at the repo root); it wins when present.
#
# Everything below is deployment identity, not org identity, so it stays tracked.
terraform {
  backend "s3" {
    key     = "aws/cesm-hpc/eun1b-dev/terraform.tfstate"
    region  = "eu-north-1"
    encrypt = true
  }
}
