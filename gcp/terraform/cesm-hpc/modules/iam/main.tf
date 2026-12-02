# =============================================================================
# IAM Service Accounts and Role Bindings
# =============================================================================
# IAM resources for CESM HPC on GCP:
#   - Cluster Service Account (compute nodes, controller)
#   - Analysis Workstation Service Account
#   - Role bindings for storage, compute, and secrets access
# =============================================================================

# -----------------------------------------------------------------------------
# Cluster Service Account
# -----------------------------------------------------------------------------

resource "google_service_account" "cluster" {
  account_id   = var.service_account_name
  display_name = "CESM HPC Cluster Service Account"
  description  = "Service account for CESM HPC cluster nodes"
  project      = var.project_id

  depends_on = [var.api_services]
}

# -----------------------------------------------------------------------------
# Compute Instance Admin Role
# -----------------------------------------------------------------------------
# Required for Slurm to manage compute node instances

resource "google_project_iam_member" "cluster_compute_admin" {
  project = var.project_id
  role    = "roles/compute.instanceAdmin.v1"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

# -----------------------------------------------------------------------------
# Service Account User Role
# -----------------------------------------------------------------------------
# Required to run instances as this service account

resource "google_project_iam_member" "cluster_service_account_user" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/iam.serviceAccountUser"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

# -----------------------------------------------------------------------------
# GCS Storage Admin Role
# -----------------------------------------------------------------------------
# Required for reading/writing CESM input/output data

resource "google_project_iam_member" "cluster_storage_admin" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/storage.objectAdmin"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

# -----------------------------------------------------------------------------
# Managed Lustre Admin Role
# -----------------------------------------------------------------------------
# Required for mounting and managing Managed Lustre shared filesystem

resource "google_project_iam_member" "cluster_lustre_admin" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/lustre.admin"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

# -----------------------------------------------------------------------------
# Secret Manager Accessor Role
# -----------------------------------------------------------------------------
# Required for accessing GitHub deploy keys for cesm-mods

resource "google_project_iam_member" "cluster_secret_accessor" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/secretmanager.secretAccessor"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

# -----------------------------------------------------------------------------
# Logging and Monitoring Roles
# -----------------------------------------------------------------------------
# Required for sending logs and metrics

resource "google_project_iam_member" "cluster_log_writer" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

resource "google_project_iam_member" "cluster_metric_writer" {
  project = var.project_id
  role    = "roles/monitoring.metricWriter"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

# -----------------------------------------------------------------------------
# OS Login Role (for IAP SSH access)
# -----------------------------------------------------------------------------

resource "google_project_iam_member" "cluster_os_login" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/compute.osLogin"
  member  = "serviceAccount:${google_service_account.cluster.email}"
}

# -----------------------------------------------------------------------------
# Analysis Workstation Service Account
# -----------------------------------------------------------------------------
# Separate service account for analysis workstations with limited permissions

resource "google_service_account" "analysis_workstation" {
  account_id   = var.workstation_service_account_name
  display_name = "CESM Analysis Workstation Service Account"
  description  = "Service account for CESM analysis workstations"
  project      = var.project_id

  depends_on = [var.api_services]
}

# Workstation storage access (read/write to GCS)
resource "google_project_iam_member" "workstation_storage" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/storage.objectAdmin"
  member  = "serviceAccount:${google_service_account.analysis_workstation.email}"
}

# Workstation logging
resource "google_project_iam_member" "workstation_logging" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.analysis_workstation.email}"
}

# Reach the cluster controller via IAP tunnel + SSH (OS Login) so climorc on the
# workstation can submit/monitor/sync CESM jobs using the workstation's own
# identity — the GCP equivalent of the AWS workstation instance role. No
# interactive `gcloud auth login` or copied credentials required.
resource "google_project_iam_member" "workstation_iap_tunnel" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/iap.tunnelResourceAccessor"
  member  = "serviceAccount:${google_service_account.analysis_workstation.email}"
}

resource "google_project_iam_member" "workstation_os_login" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/compute.osLogin"
  member  = "serviceAccount:${google_service_account.analysis_workstation.email}"
}

resource "google_project_iam_member" "workstation_compute_viewer" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
  role    = "roles/compute.viewer"
  member  = "serviceAccount:${google_service_account.analysis_workstation.email}"
}

# The Slurm controller runs as the project's default compute service account, so
# OS Login SSH into it requires the workstation SA to be able to "act as" that SA
# (roles/iam.serviceAccountUser on it). Without this, OS Login authenticates the
# workstation SA but the controller's sshd still rejects the key with
# "Permission denied (publickey)" — the caller-side grants above (osLogin, IAP,
# viewer) are necessary but not sufficient. See #130.
data "google_compute_default_service_account" "default" {
  count   = var.isolated_readiness ? 0 : 1
  project = var.project_id
}

resource "google_service_account_iam_member" "workstation_act_as_controller_sa" {
  count              = var.isolated_readiness ? 0 : 1
  service_account_id = "projects/${var.project_id}/serviceAccounts/${data.google_compute_default_service_account.default[0].email}"
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.analysis_workstation.email}"
}

resource "google_service_account_iam_member" "cluster_service_account_user" {
  count              = var.isolated_readiness ? 1 : 0
  service_account_id = google_service_account.cluster.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.cluster.email}"
}

moved {
  from = google_project_iam_member.cluster_service_account_user
  to   = google_project_iam_member.cluster_service_account_user[0]
}
moved {
  from = google_project_iam_member.cluster_storage_admin
  to   = google_project_iam_member.cluster_storage_admin[0]
}
moved {
  from = google_project_iam_member.cluster_lustre_admin
  to   = google_project_iam_member.cluster_lustre_admin[0]
}
moved {
  from = google_project_iam_member.cluster_secret_accessor
  to   = google_project_iam_member.cluster_secret_accessor[0]
}
moved {
  from = google_project_iam_member.cluster_os_login
  to   = google_project_iam_member.cluster_os_login[0]
}
moved {
  from = google_project_iam_member.workstation_storage
  to   = google_project_iam_member.workstation_storage[0]
}
moved {
  from = google_project_iam_member.workstation_logging
  to   = google_project_iam_member.workstation_logging[0]
}
moved {
  from = google_project_iam_member.workstation_iap_tunnel
  to   = google_project_iam_member.workstation_iap_tunnel[0]
}
moved {
  from = google_project_iam_member.workstation_os_login
  to   = google_project_iam_member.workstation_os_login[0]
}
moved {
  from = google_project_iam_member.workstation_compute_viewer
  to   = google_project_iam_member.workstation_compute_viewer[0]
}
moved {
  from = google_service_account_iam_member.workstation_act_as_controller_sa
  to   = google_service_account_iam_member.workstation_act_as_controller_sa[0]
}

# An earlier external module used this unindexed self-act-as address.
moved {
  from = google_service_account_iam_member.cluster_service_account_user
  to   = google_service_account_iam_member.cluster_service_account_user[0]
}
