terraform {
  backend "s3" {
    key     = "aws/cesm-hpc/xxn1b/terraform.tfstate"
    region  = "xx-north-1"
    encrypt = true
  }
}
