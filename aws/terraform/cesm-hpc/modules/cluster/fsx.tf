# =============================================================================
# FSx for Lustre - Standalone Resource
# =============================================================================
# This file creates FSx for Lustre as a Terraform-managed resource that
# persists independently of the ParallelCluster lifecycle.
#
# Usage:
#   Set manage_fsx_externally = true in terraform.tfvars to use this resource.
#   When false, FSx is managed by ParallelCluster (deleted with cluster).
# =============================================================================

# -----------------------------------------------------------------------------
# FSx for Lustre File System
# -----------------------------------------------------------------------------

resource "aws_fsx_lustre_file_system" "cesm" {
  count = var.manage_fsx_externally ? 1 : 0

  storage_capacity   = var.fsx_storage_capacity
  subnet_ids         = [module.networking.private_subnet_id]
  security_group_ids = [module.security_groups.fsx_security_group_id]

  deployment_type = var.fsx_deployment_type

  # Per-unit throughput only applies to PERSISTENT deployments
  per_unit_storage_throughput = (
    var.fsx_deployment_type == "PERSISTENT_1" ||
    var.fsx_deployment_type == "PERSISTENT_2"
  ) ? var.fsx_per_unit_throughput : null

  # Performance and storage options
  data_compression_type = "LZ4"

  # Use SSD storage for better performance (only for PERSISTENT_2)
  dynamic "log_configuration" {
    for_each = var.fsx_deployment_type == "PERSISTENT_2" ? [1] : []
    content {
      level = "WARN_ERROR"
    }
  }

  tags = merge(var.additional_tags, {
    Name        = "${var.project_name}-fsx"
    Cluster     = var.cluster_name
    Component   = "storage"
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "terraform"
  })

  lifecycle {
    prevent_destroy = false
  }
}

# -----------------------------------------------------------------------------
# Data Repository Associations (for PERSISTENT_2 S3 integration)
# -----------------------------------------------------------------------------

resource "aws_fsx_data_repository_association" "cesm_input" {
  count = var.manage_fsx_externally ? 1 : 0

  file_system_id       = aws_fsx_lustre_file_system.cesm[0].id
  file_system_path     = "/${var.fsx_import_prefix}"
  data_repository_path = "s3://${var.s3_data_bucket}/${var.fsx_import_prefix}/"

  s3 {
    auto_export_policy {
      events = ["NEW", "CHANGED", "DELETED"]
    }
    auto_import_policy {
      events = ["NEW", "CHANGED", "DELETED"]
    }
  }

  # Initial S3<->Lustre metadata import can exceed 30m on a populated bucket
  # (observed on the dev input prefix), so allow a longer create window.
  timeouts {
    create = "60m"
    delete = "30m"
  }

  tags = merge(var.additional_tags, {
    Name      = "${var.project_name}-dra-input"
    Project   = var.project_name
    Component = "storage"
  })
}

resource "aws_fsx_data_repository_association" "cesm_output" {
  count = var.manage_fsx_externally ? 1 : 0

  file_system_id       = aws_fsx_lustre_file_system.cesm[0].id
  file_system_path     = "/${var.fsx_export_prefix}"
  data_repository_path = "s3://${var.s3_data_bucket}/${var.fsx_export_prefix}/"

  s3 {
    auto_export_policy {
      events = ["NEW", "CHANGED", "DELETED"]
    }
    auto_import_policy {
      events = ["NEW", "CHANGED", "DELETED"]
    }
  }

  # Match the input DRA: allow a longer create window for the initial import.
  timeouts {
    create = "60m"
    delete = "30m"
  }

  tags = merge(var.additional_tags, {
    Name      = "${var.project_name}-dra-output"
    Project   = var.project_name
    Component = "storage"
  })
}
