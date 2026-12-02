# =============================================================================
# GCP API Services
# =============================================================================
# Enables the required GCP APIs for the CESM HPC infrastructure.
# =============================================================================

# -----------------------------------------------------------------------------
# Core APIs
# -----------------------------------------------------------------------------

resource "google_project_service" "compute" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "compute.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "iam" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "iam.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "cloudresourcemanager" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "cloudresourcemanager.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "serviceusage" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "serviceusage.googleapis.com"
  disable_on_destroy = false
}

# -----------------------------------------------------------------------------
# Storage APIs
# -----------------------------------------------------------------------------

resource "google_project_service" "storage" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "storage.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "file" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "file.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "lustre" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "lustre.googleapis.com"
  disable_on_destroy = false
}

# -----------------------------------------------------------------------------
# Security APIs
# -----------------------------------------------------------------------------

resource "google_project_service" "secretmanager" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "secretmanager.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "iap" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "iap.googleapis.com"
  disable_on_destroy = false
}

# -----------------------------------------------------------------------------
# Networking APIs
# -----------------------------------------------------------------------------

resource "google_project_service" "servicenetworking" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "servicenetworking.googleapis.com"
  disable_on_destroy = false
}

# -----------------------------------------------------------------------------
# Monitoring APIs (optional but recommended)
# -----------------------------------------------------------------------------

resource "google_project_service" "monitoring" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "monitoring.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "logging" {
  count              = var.manage_project_apis ? 1 : 0
  project            = var.project_id
  service            = "logging.googleapis.com"
  disable_on_destroy = false
}

moved {
  from = google_project_service.compute
  to   = google_project_service.compute[0]
}
moved {
  from = google_project_service.iam
  to   = google_project_service.iam[0]
}
moved {
  from = google_project_service.cloudresourcemanager
  to   = google_project_service.cloudresourcemanager[0]
}
moved {
  from = google_project_service.serviceusage
  to   = google_project_service.serviceusage[0]
}
moved {
  from = google_project_service.storage
  to   = google_project_service.storage[0]
}
moved {
  from = google_project_service.file
  to   = google_project_service.file[0]
}
moved {
  from = google_project_service.lustre
  to   = google_project_service.lustre[0]
}
moved {
  from = google_project_service.secretmanager
  to   = google_project_service.secretmanager[0]
}
moved {
  from = google_project_service.iap
  to   = google_project_service.iap[0]
}
moved {
  from = google_project_service.servicenetworking
  to   = google_project_service.servicenetworking[0]
}
moved {
  from = google_project_service.monitoring
  to   = google_project_service.monitoring[0]
}
moved {
  from = google_project_service.logging
  to   = google_project_service.logging[0]
}
