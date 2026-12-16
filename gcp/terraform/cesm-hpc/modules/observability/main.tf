# =============================================================================
# Observability — where the controller's collector sends the cluster's signals
# =============================================================================
# Each cluster ships into its own project, with the cluster's service account
# (roles/logging.logWriter + roles/monitoring.metricWriter, from the iam module):
#   - Cloud Logging, log `climorc`        (CESM events, errors, timing; _Default, 30 days)
#   - Cloud Logging, log `climorc-jobs`   (one record per Slurm job) -> the bucket below
#   - Managed Service for Prometheus      (Slurm exporter)
# Syslog, the Slurm daemons' logs and host metrics come from the image's Ops Agent.
# What is emitted, and its labels, is docs/observability.md.
#
# The job records get their own bucket so a cost or usage question can look back
# further than _Default's 30 days. They are ~1 KB per job, so its cost is negligible
# whatever the job count.
# =============================================================================

terraform {
  required_providers {
    google = { source = "hashicorp/google", version = ">= 5.0" }
    random = { source = "hashicorp/random", version = ">= 3.0" }
  }
}

# A deleted log bucket's name stays reserved for 7 days, so a fixed name would
# fail a dev cluster's destroy-and-redeploy. The suffix changes only on recreate.
resource "random_id" "jobs_bucket" {
  byte_length = 3
}

resource "google_logging_project_bucket_config" "jobs" {
  project        = var.project_id
  location       = "global"
  bucket_id      = "climorc-jobs-${var.cluster_name}-${random_id.jobs_bucket.hex}"
  retention_days = var.job_record_retention_days
  description    = "Slurm job records of ${var.cluster_name} (climorc)"
}

resource "google_logging_project_sink" "jobs" {
  project     = var.project_id
  name        = "climorc-jobs-${var.cluster_name}"
  destination = "logging.googleapis.com/${google_logging_project_bucket_config.jobs.id}"
  filter      = "logName=\"projects/${var.project_id}/logs/climorc-jobs\" AND labels.cluster=\"${var.cluster_name}\""
  # Same-project log bucket: no writer identity to grant.
  unique_writer_identity = true
}
