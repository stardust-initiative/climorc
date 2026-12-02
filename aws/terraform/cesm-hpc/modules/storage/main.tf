# =============================================================================
# S3 Storage
# =============================================================================
# S3 bucket for CESM input and output data.
# Data is organized with input/ and output/ prefixes.
#
# When create_storage = false, the module references an existing bucket and
# secret via data sources instead of creating them. This supports deployments
# that share storage with another environment (e.g., dev sharing with prod).
# =============================================================================

# -----------------------------------------------------------------------------
# Locals: resolve bucket reference from either resource or data source
# -----------------------------------------------------------------------------

locals {
  s3_bucket_name = var.create_storage ? aws_s3_bucket.cesm_data[0].bucket : data.aws_s3_bucket.cesm_data[0].bucket
  s3_bucket_id   = var.create_storage ? aws_s3_bucket.cesm_data[0].id : data.aws_s3_bucket.cesm_data[0].id
  s3_bucket_arn  = var.create_storage ? aws_s3_bucket.cesm_data[0].arn : data.aws_s3_bucket.cesm_data[0].arn
}

# -----------------------------------------------------------------------------
# S3 Bucket (created only when create_storage = true)
# -----------------------------------------------------------------------------

resource "aws_s3_bucket" "cesm_data" {
  count  = var.create_storage ? 1 : 0
  bucket = var.s3_data_bucket

  tags = merge(var.additional_tags, {
    Name    = var.s3_data_bucket
    Project = var.project_name
  })

  # CESM run output lives here — never let terraform destroy it (matches the
  # GCP data bucket's prevent_destroy). To intentionally decommission, remove
  # this block and empty the bucket first. force_destroy is left unset (false)
  # so even then a non-empty bucket won't be silently deleted.
  lifecycle {
    prevent_destroy = true
  }
}

data "aws_s3_bucket" "cesm_data" {
  count  = var.create_storage ? 0 : 1
  bucket = var.s3_data_bucket
}

resource "aws_s3_bucket_versioning" "cesm_data" {
  count  = var.create_storage ? 1 : 0
  bucket = aws_s3_bucket.cesm_data[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "cesm_data" {
  count  = var.create_storage ? 1 : 0
  bucket = aws_s3_bucket.cesm_data[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# -----------------------------------------------------------------------------
# S3 Bucket Policy for FSx for Lustre
# -----------------------------------------------------------------------------
# FSx for Lustre requires access to the S3 bucket for data repository association.
# This policy allows the FSx service to read/write objects for import/export.

resource "aws_s3_bucket_policy" "cesm_data_fsx" {
  count  = var.create_storage ? 1 : 0
  bucket = aws_s3_bucket.cesm_data[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "FSxLustreAccess"
        Effect = "Allow"
        Principal = {
          Service = "fsx.amazonaws.com"
        }
        Action = [
          "s3:GetObject",
          "s3:PutObject",
          "s3:DeleteObject",
          "s3:GetObjectVersion",
          "s3:GetObjectVersionTagging",
          "s3:GetObjectTagging",
          "s3:PutObjectTagging",
          "s3:PutObjectVersionTagging"
        ]
        Resource = "${aws_s3_bucket.cesm_data[0].arn}/*"
        Condition = {
          ArnLike = {
            "aws:SourceArn" = "arn:aws:fsx:${var.aws_region}:${var.account_id}:file-system/*"
          }
        }
      },
      {
        Sid    = "FSxLustreBucketAccess"
        Effect = "Allow"
        Principal = {
          Service = "fsx.amazonaws.com"
        }
        Action = [
          "s3:ListBucket",
          "s3:GetBucketLocation"
        ]
        Resource = aws_s3_bucket.cesm_data[0].arn
        Condition = {
          ArnLike = {
            "aws:SourceArn" = "arn:aws:fsx:${var.aws_region}:${var.account_id}:file-system/*"
          }
        }
      },
      {
        Sid    = "ParallelClusterLambdaAccess"
        Effect = "Allow"
        Principal = {
          AWS = "*"
        }
        Action = [
          "s3:ListBucket",
          "s3:GetBucketLocation"
        ]
        Resource = aws_s3_bucket.cesm_data[0].arn
        Condition = {
          StringLike = {
            "aws:PrincipalArn" = "arn:aws:iam::${var.account_id}:role/ParallelCluster*"
          }
        }
      },
      {
        Sid    = "ParallelClusterLambdaObjectAccess"
        Effect = "Allow"
        Principal = {
          AWS = "*"
        }
        Action = [
          "s3:GetObject",
          "s3:PutObject",
          "s3:DeleteObject"
        ]
        Resource = "${aws_s3_bucket.cesm_data[0].arn}/*"
        Condition = {
          StringLike = {
            "aws:PrincipalArn" = "arn:aws:iam::${var.account_id}:role/ParallelCluster*"
          }
        }
      }
    ]
  })
}

# -----------------------------------------------------------------------------
# S3 Folder Structure
# -----------------------------------------------------------------------------
# S3 "folders" are virtual (just key prefixes). The cesm-input/ and output/
# prefixes exist because files are stored there. We only create fsx-backup/
# as an explicit marker for the backup destination.

resource "aws_s3_object" "fsx_backup_folder" {
  count        = var.create_storage ? 1 : 0
  bucket       = aws_s3_bucket.cesm_data[0].id
  key          = "fsx-backup/"
  content_type = "application/x-directory"
  content      = ""

  tags = merge(var.additional_tags, {
    Name    = "fsx-backup-folder"
    Project = var.project_name
  })
}

# -----------------------------------------------------------------------------
# CESM Bootstrap Script
# -----------------------------------------------------------------------------
# init_cesm.sh is fetched from S3 by ParallelCluster's OnNodeConfigured action.
# All other runtime scripts and CESM/observability configs are installed by
# Ansible (the default config layer), not mirrored to S3 here.
resource "aws_s3_object" "cesm_init_script" {
  count        = var.create_storage ? 1 : 0
  bucket       = aws_s3_bucket.cesm_data[0].id
  key          = "${var.scripts_s3_prefix}init_cesm.sh"
  source       = "${var.repo_shared_scripts_dir}/init_cesm.sh"
  content_type = "text/x-shellscript"
  etag         = filemd5("${var.repo_shared_scripts_dir}/init_cesm.sh")

  tags = merge(var.additional_tags, {
    Name    = "cesm-init-script"
    Project = var.project_name
  })
}
