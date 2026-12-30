terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.5"
    }
  }
}

provider "google" {
  project = var.project_id

  default_labels = {
    project    = "workstations"
    component  = "workstation"
    managed-by = "terraform"
  }
}
