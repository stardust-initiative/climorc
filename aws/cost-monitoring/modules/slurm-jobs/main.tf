# Slurm workload-cost adapter — self-contained per-job store (account scope).
#
# Cloud / cluster / per-resource spend is monitored NATIVELY (Cost Explorer + Budgets,
# grouped by the `Cluster` tag) — there is no billing pipeline. This module is only the
# per-job piece no cloud tool provides: an S3 bucket + Glue/Athena where the epilog
# (shared/cost-monitoring/adapters/slurm/cost_epilog.sh) writes one JSON record per job;
# `job_costs` reads it, `instance_prices` prices it, `v_job_costs` joins them.
# Requires Slurm accounting on the cluster. Non-Slurm clusters don't deploy this.

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0"
    }
  }
}

locals {
  bucket_arn = "arn:aws:s3:::${var.data_bucket}"
}

# --- S3 store + Glue db + Athena workgroup ---
resource "aws_s3_bucket" "cost" {
  bucket = var.data_bucket
  tags   = var.tags
}

resource "aws_s3_bucket_public_access_block" "cost" {
  bucket                  = aws_s3_bucket.cost.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_glue_catalog_database" "cost" {
  name = var.glue_database
}

resource "aws_athena_workgroup" "cost" {
  name = var.name_prefix

  configuration {
    result_configuration {
      output_location = "s3://${var.data_bucket}/${var.athena_results_prefix}/"
    }
  }
}

# --- per-job tables + view + epilog access ---
resource "aws_glue_catalog_table" "job_costs" {
  name          = "job_costs"
  database_name = aws_glue_catalog_database.cost.name
  table_type    = "EXTERNAL_TABLE"
  parameters    = { classification = "json" }

  storage_descriptor {
    location      = "s3://${var.data_bucket}/${var.per_job_prefix}/"
    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      serialization_library = "org.openx.data.jsonserde.JsonSerDe"
    }

    dynamic "columns" {
      for_each = {
        job_id        = "string", cluster = "string", cloud = "string", partition = "string",
        instance_type = "string", user = "string", job_name = "string", state = "string",
        start         = "string", end = "string", elapsed_s = "bigint", alloc_nodes = "bigint",
        alloc_cpus    = "bigint", node_seconds = "bigint", inserted_at = "string",
      }
      content {
        name = columns.key
        type = columns.value
      }
    }
  }
}

resource "aws_glue_catalog_table" "instance_prices" {
  name          = "instance_prices"
  database_name = aws_glue_catalog_database.cost.name
  table_type    = "EXTERNAL_TABLE"
  parameters    = { classification = "csv", "skip.header.line.count" = "1" }

  storage_descriptor {
    location      = "s3://${var.data_bucket}/${var.prices_prefix}/"
    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.serde2.OpenCSVSerde"
      parameters            = { separatorChar = "," }
    }

    # Ordered list — OpenCSVSerde maps by POSITION, and Terraform iterates maps
    # alphabetically, so the columns MUST be a list to match the CSV column order.
    dynamic "columns" {
      for_each = [
        { name = "cloud", type = "string" },
        { name = "region", type = "string" },
        { name = "instance_type", type = "string" },
        { name = "lifecycle", type = "string" },
        { name = "price_per_hour", type = "string" },
        { name = "effective_date", type = "string" },
      ]
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }
}

resource "aws_iam_policy" "epilog_write" {
  name        = "${var.name_prefix}-epilog-write"
  description = "Allow the Slurm cost epilog to write per-job records to S3."
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject"]
      Resource = "${local.bucket_arn}/${var.per_job_prefix}/*"
    }]
  })
}

# v_job_costs view — shipped as a named query to run once (Athena views aren't cleanly TF-managed).
resource "aws_athena_named_query" "v_job_costs" {
  name      = "${var.name_prefix}-create-v_job_costs"
  database  = aws_glue_catalog_database.cost.name
  workgroup = aws_athena_workgroup.cost.name
  query     = <<-SQL
    CREATE OR REPLACE VIEW v_job_costs AS
    SELECT
      j.*,
      COALESCE(p.price, 0)                              AS unit_price,
      (j.node_seconds / 3600.0) * COALESCE(p.price, 0)  AS est_cost
    FROM job_costs j
    LEFT JOIN (
      SELECT cloud, instance_type, lifecycle,
             max_by(CAST(price_per_hour AS double), date(effective_date)) AS price
      FROM instance_prices
      GROUP BY cloud, instance_type, lifecycle
    ) p
      ON p.cloud = j.cloud AND p.instance_type = j.instance_type AND p.lifecycle = 'on-demand'
  SQL
}
