# =============================================================================
# Bucket Sync via Storage Transfer Service
# =============================================================================
# Syncs CESM run output from every cluster whose data bucket is not the sink into
# the GCS EU bucket. Each cluster's output lands in output/runs-PROVIDER-ALIAS-ENV/
# for consistent naming across clouds.
#
# Which jobs exist is NOT listed here -- it is bucket-sync.yaml's `jobs:` map, read
# below. A copy of the list in this header would be one more thing to forget when a
# cluster is added; tests/test_config.py asserts the registry covers every cluster.
#
# All run on recurring schedules (`interval_hours`), staggered by the per-job minute.
# =============================================================================

locals {
  # Topology comes from the shared bucket-sync registry (issue #152) — the SAME
  # file `climorc bucket-sync` reads, so job definitions live in exactly one place.
  # Resolution: bucket-sync.yaml (gitignored) → bucket-sync.yaml.example.
  # var.bucket_sync_file wins so the registry can live in a config repo (or a user
  # config dir) rather than beside this root; the relative fallback keeps a plain
  # `terraform apply` from inside a checkout working unchanged.
  bsync_file = var.bucket_sync_file != "" ? var.bucket_sync_file : (fileexists("${path.module}/../bucket-sync.yaml") ? "${path.module}/../bucket-sync.yaml" : "${path.module}/../bucket-sync.yaml.example")
  bsync      = yamldecode(file(local.bsync_file))

  gcs_data_bucket           = var.gcs_data_bucket != "" ? var.gcs_data_bucket : replace(local.bsync.dest_bucket, "{prefix}", var.prefix)
  schedule_interval_seconds = try(local.bsync.interval_hours, var.schedule_hours) * 3600
  iam_user_name             = "cesm-s3-sync-reader"

  # Resolve {prefix} in every job's source bucket, keyed by alias (the job's
  # stable identity — becomes the custom transfer-job name below).
  sync_jobs = {
    for alias, job in local.bsync.jobs : alias => merge(job, {
      source_bucket = replace(job.source_bucket, "{prefix}", var.prefix)
    })
  }

  aws_sync_jobs = { for alias, job in local.sync_jobs : alias => job if job.cloud == "aws" }
  gcs_sync_jobs = { for alias, job in local.sync_jobs : alias => job if job.cloud == "gcs" }

  # All S3 source buckets that need IAM read access
  s3_source_buckets = toset([for k, v in local.aws_sync_jobs : v.source_bucket])
}

# =============================================================================
# Enable APIs
# =============================================================================

resource "google_project_service" "storagetransfer" {
  project            = var.project_id
  service            = "storagetransfer.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "secretmanager" {
  project            = var.project_id
  service            = "secretmanager.googleapis.com"
  disable_on_destroy = false
}

# =============================================================================
# AWS IAM — read-only S3 access for the sync
# =============================================================================

resource "aws_iam_user" "s3_sync_reader" {
  name = local.iam_user_name
}

resource "aws_iam_user_policy" "s3_read_only" {
  name = "cesm-s3-sync-read-only"
  user = aws_iam_user.s3_sync_reader.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = ["s3:GetObject", "s3:ListBucket"]
        Resource = flatten([
          for bucket in local.s3_source_buckets : [
            "arn:aws:s3:::${bucket}",
            "arn:aws:s3:::${bucket}/*",
          ]
        ])
      }
    ]
  })
}

resource "aws_iam_access_key" "s3_sync_reader" {
  user = aws_iam_user.s3_sync_reader.name
}

# =============================================================================
# Secret Manager — store AWS credentials
# =============================================================================

resource "google_secret_manager_secret" "aws_credentials" {
  project   = var.project_id
  secret_id = var.aws_credentials_secret_id

  replication {
    auto {}
  }

  depends_on = [google_project_service.secretmanager]
}

resource "google_secret_manager_secret_version" "aws_credentials" {
  secret = google_secret_manager_secret.aws_credentials.id
  secret_data = jsonencode({
    accessKeyId     = aws_iam_access_key.s3_sync_reader.id
    secretAccessKey = aws_iam_access_key.s3_sync_reader.secret
  })
}

# =============================================================================
# IAM — Grant STS service agent access
# =============================================================================

data "google_storage_transfer_project_service_account" "default" {
  project = var.project_id

  depends_on = [google_project_service.storagetransfer]
}

# Write access on destination bucket (EU)
resource "google_storage_bucket_iam_member" "sts_dest_admin" {
  bucket = local.gcs_data_bucket
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${data.google_storage_transfer_project_service_account.default.email}"
}

resource "google_storage_bucket_iam_member" "sts_dest_reader" {
  bucket = local.gcs_data_bucket
  role   = "roles/storage.legacyBucketReader"
  member = "serviceAccount:${data.google_storage_transfer_project_service_account.default.email}"
}

# NOTE: read access on the GCS *source* buckets is granted by the cluster
# storage module (gcp/terraform/cesm-hpc/modules/storage), co-located with each
# bucket so a recreated bucket is born with the binding and bucket-sync never
# loses source access on bucket recreation. bucket-sync only manages the
# destination (sink) bindings above. (issue #93)

# =============================================================================
# Storage Transfer Jobs — AWS S3 sources
# =============================================================================

resource "google_storage_transfer_job" "aws" {
  for_each = local.aws_sync_jobs

  # Stable custom name derived from the alias, so `climorc bucket-sync` references
  # the job by alias without needing the GCP-assigned numeric ID (issue #152).
  name        = "transferJobs/${var.prefix}-${each.key}"
  project     = var.project_id
  description = "Sync s3://${each.value.source_bucket}/output/runs/ → gs://${local.gcs_data_bucket}/${each.value.dest_prefix}"

  transfer_spec {
    aws_s3_data_source {
      bucket_name = each.value.source_bucket
      path        = "output/runs/"

      aws_access_key {
        access_key_id     = aws_iam_access_key.s3_sync_reader.id
        secret_access_key = aws_iam_access_key.s3_sync_reader.secret
      }
    }

    gcs_data_sink {
      bucket_name = local.gcs_data_bucket
      path        = each.value.dest_prefix
    }
  }

  schedule {
    schedule_start_date {
      year  = tonumber(formatdate("YYYY", plantimestamp()))
      month = tonumber(formatdate("M", plantimestamp()))
      day   = tonumber(formatdate("D", plantimestamp()))
    }

    start_time_of_day {
      hours   = 2
      minutes = each.value.minute
      seconds = 0
      nanos   = 0
    }

    repeat_interval = "${local.schedule_interval_seconds}s"
  }

  depends_on = [
    google_project_service.storagetransfer,
    google_storage_bucket_iam_member.sts_dest_admin,
    google_storage_bucket_iam_member.sts_dest_reader,
  ]

  lifecycle {
    ignore_changes = [schedule[0].schedule_start_date]
  }
}

# =============================================================================
# Storage Transfer Jobs — GCS sources
# =============================================================================

resource "google_storage_transfer_job" "gcs" {
  for_each = local.gcs_sync_jobs

  name        = "transferJobs/${var.prefix}-${each.key}"
  project     = var.project_id
  description = "Sync gs://${each.value.source_bucket}/output/runs/ → gs://${local.gcs_data_bucket}/${each.value.dest_prefix}"

  transfer_spec {
    gcs_data_source {
      bucket_name = each.value.source_bucket
      path        = "output/runs/"
    }

    gcs_data_sink {
      bucket_name = local.gcs_data_bucket
      path        = each.value.dest_prefix
    }
  }

  schedule {
    schedule_start_date {
      year  = tonumber(formatdate("YYYY", plantimestamp()))
      month = tonumber(formatdate("M", plantimestamp()))
      day   = tonumber(formatdate("D", plantimestamp()))
    }

    start_time_of_day {
      hours   = 2
      minutes = each.value.minute
      seconds = 0
      nanos   = 0
    }

    repeat_interval = "${local.schedule_interval_seconds}s"
  }

  depends_on = [
    google_project_service.storagetransfer,
    google_storage_bucket_iam_member.sts_dest_admin,
    google_storage_bucket_iam_member.sts_dest_reader,
  ]

  lifecycle {
    ignore_changes = [schedule[0].schedule_start_date]
  }
}
