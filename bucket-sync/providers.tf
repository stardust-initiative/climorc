# =============================================================================
# Terraform Providers Configuration
# =============================================================================
# S3-to-GCS bucket sync via Google Storage Transfer Service.
# Uses both AWS (IAM user for S3 read access) and Google (STS, Secret Manager).
# =============================================================================

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.5"
    }

    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.57"
    }
  }
}

# -----------------------------------------------------------------------------
# Google Cloud Provider
# -----------------------------------------------------------------------------

provider "google" {
  project = var.project_id

  default_labels = {
    project    = "cesm-bucket-sync"
    managed-by = "terraform"
  }
}

# -----------------------------------------------------------------------------
# AWS Provider
# -----------------------------------------------------------------------------

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile
}
