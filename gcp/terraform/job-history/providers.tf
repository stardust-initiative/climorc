terraform {
  required_version = ">= 1.5"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 5.0"
    }
  }
}

provider "google" {
  project = var.project_id

  default_labels = {
    project    = "climorc-job-history"
    component  = "job-history"
    managed-by = "terraform"
  }
}
