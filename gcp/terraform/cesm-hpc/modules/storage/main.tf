# =============================================================================
# GCS Storage
# =============================================================================
# GCS buckets for CESM input and output data.
# Data is organized with input/ and output/runs/ prefixes.
# =============================================================================

# -----------------------------------------------------------------------------
# Data Bucket (Input and Output)
# -----------------------------------------------------------------------------

resource "google_storage_bucket" "cesm_data" {
  name          = var.gcs_data_bucket
  project       = var.project_id
  location      = var.region
  storage_class = "STANDARD"

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  # Lifecycle rules for output data (archive old runs)
  lifecycle_rule {
    condition {
      age            = 90
      matches_prefix = ["output/runs/"]
      with_state     = "ANY"
    }
    action {
      type          = "SetStorageClass"
      storage_class = "NEARLINE"
    }
  }

  lifecycle_rule {
    condition {
      age            = 365
      matches_prefix = ["output/runs/"]
      with_state     = "ANY"
    }
    action {
      type          = "SetStorageClass"
      storage_class = "COLDLINE"
    }
  }

  labels = merge(var.additional_labels, {
    purpose = "cesm-data"
  })

  # Protect data bucket from accidental deletion (e.g. terraform destroy of dev clusters).
  # To truly delete: terraform state rm the resource first, then delete manually.
  lifecycle {
    prevent_destroy = true
  }

  depends_on = [var.api_services]
}

# -----------------------------------------------------------------------------
# Folder Structure (virtual folders via empty objects)
# -----------------------------------------------------------------------------

# Input data folder marker
resource "google_storage_bucket_object" "input_folder" {
  name         = "${var.input_prefix}/"
  bucket       = google_storage_bucket.cesm_data.name
  content      = " "
  content_type = "application/x-directory"
}

# Output runs folder marker
resource "google_storage_bucket_object" "output_runs_folder" {
  name         = "${var.output_runs_prefix}/"
  bucket       = google_storage_bucket.cesm_data.name
  content      = " "
  content_type = "application/x-directory"
}

# -----------------------------------------------------------------------------
# IAM Bindings for Service Accounts
# -----------------------------------------------------------------------------

# Data bucket - full access for cluster service account
resource "google_storage_bucket_iam_member" "cesm_data_cluster_admin" {
  bucket = google_storage_bucket.cesm_data.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${var.cluster_service_account_email}"
}

# Data bucket - viewer for analysis workstation
resource "google_storage_bucket_iam_member" "cesm_data_workstation_viewer" {
  bucket = google_storage_bucket.cesm_data.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${var.workstation_service_account_email}"
}

# Data bucket - read access for the Storage Transfer Service agent (bucket-sync).
# Co-located with the bucket so a recreated bucket is born with the binding;
# this is what keeps the cross-region/cloud bucket-sync jobs (bucket-sync/) from
# losing source access whenever a data bucket is recreated outside the
# bucket-sync state — the drift that previously broke `bucket-sync run`. (issue #93)
data "google_storage_transfer_project_service_account" "default" {
  count   = var.grant_storage_transfer_read ? 1 : 0
  project = var.project_id
}

resource "google_storage_bucket_iam_member" "sts_viewer" {
  count  = var.grant_storage_transfer_read ? 1 : 0
  bucket = google_storage_bucket.cesm_data.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${data.google_storage_transfer_project_service_account.default[0].email}"
}

resource "google_storage_bucket_iam_member" "sts_legacy_reader" {
  count  = var.grant_storage_transfer_read ? 1 : 0
  bucket = google_storage_bucket.cesm_data.name
  role   = "roles/storage.legacyBucketReader"
  member = "serviceAccount:${data.google_storage_transfer_project_service_account.default[0].email}"
}
