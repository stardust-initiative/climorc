# =============================================================================
# Job history — Athena tables over the Slurm accounting data each cluster keeps in
# its data bucket (shared/scripts/job_records.py; docs/observability.md):
#
#   s3://<bucket>/slurm/cluster=<cluster>/jobs/<first submit UTC>_<job id>.json
#   s3://<bucket>/slurm/cluster=<cluster>/node-events/<YYYY-MM-DD>.json
#
# The files outlive their cluster, and so do these tables: this root is long-lived
# and holds metadata only (a Glue database, tables, a view, an Athena workgroup and
# its results bucket). Nothing runs; a query is billed by the bytes it reads.
#
# Tables:
#   jobs          one row per job: identity columns, `sacct` = the job's
#                 `sacct --json` objects (every attempt and step) as JSON text
#   job_attempts  view: one row per attempt, with the fields cost needs
#   node_events   one row per `sacctmgr show event` row
# Partition `cluster` (one per cluster, pointing at its bucket).
# =============================================================================

data "aws_caller_identity" "current" {}

locals {
  serde  = "org.openx.data.jsonserde.JsonSerDe"
  input  = "org.apache.hadoop.mapred.TextInputFormat"
  output = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"
  # `case` is reserved in Athena SQL, so the column is case_name. Keys are matched
  # exactly: case-insensitive matching would fold distinct keys together.
  job_serde_params = { "mapping.case_name" = "case", "case.insensitive" = "false" }

  job_columns = [
    { name = "job_key", type = "string", comment = "<cluster>/<job id>/<first submit UTC>: unique for good" },
    { name = "cloud", type = "string", comment = "aws or gcp" },
    { name = "job_id", type = "string", comment = "Slurm job id (restarts when a cluster is recreated)" },
    { name = "submit", type = "string", comment = "First submit, ISO 8601 UTC" },
    { name = "case_name", type = "string", comment = "CESM case (CASE in env_case.xml), if any" },
    { name = "attempts", type = "int", comment = "Number of attempts (a requeue adds one)" },
    { name = "instance_types", type = "string", comment = "JSON array: each attempt's machine type, in sacct's order" },
    { name = "sacct", type = "string", comment = "JSON array: sacct --json job objects, one per attempt" },
  ]
  event_columns = [
    { name = "slurm_cluster", type = "string", comment = "Slurm's cluster name" },
    { name = "cluster_nodes", type = "string", comment = "" },
    { name = "node_name", type = "string", comment = "Empty for cluster events" },
    { name = "time_start", type = "string", comment = "UTC" },
    { name = "time_end", type = "string", comment = "UTC; Unknown while open" },
    { name = "duration", type = "string", comment = "" },
    { name = "event", type = "string", comment = "Node or Cluster" },
    { name = "state", type = "string", comment = "" },
    { name = "state_raw", type = "string", comment = "" },
    { name = "reason", type = "string", comment = "" },
    { name = "user", type = "string", comment = "" },
    { name = "tres", type = "string", comment = "" },
  ]
  tables = {
    jobs        = { dir = "jobs", columns = local.job_columns, params = local.job_serde_params }
    node_events = { dir = "node-events", columns = local.event_columns, params = { "case.insensitive" = "false" } }
  }
  partitions = {
    for pair in setproduct(keys(local.tables), keys(var.clusters)) :
    "${pair[0]}/${pair[1]}" => { table = pair[0], cluster = pair[1] }
  }
  first_bucket = values(var.clusters)[0].bucket
}

resource "aws_glue_catalog_database" "this" {
  name        = var.database_name
  description = "Slurm job history of every climorc cluster, read from its data bucket"
}

resource "aws_glue_catalog_table" "this" {
  for_each      = local.tables
  database_name = aws_glue_catalog_database.this.name
  name          = each.key
  table_type    = "EXTERNAL_TABLE"
  parameters    = { classification = "json", EXTERNAL = "TRUE" }

  partition_keys {
    name    = "cluster"
    type    = "string"
    comment = "climorc cluster name"
  }

  storage_descriptor {
    # Each partition has its own location (its cluster's bucket); this one is unused.
    location      = "s3://${local.first_bucket}/slurm/"
    input_format  = local.input
    output_format = local.output

    ser_de_info {
      serialization_library = local.serde
      parameters            = each.value.params
    }

    dynamic "columns" {
      for_each = each.value.columns
      content {
        name    = columns.value.name
        type    = columns.value.type
        comment = columns.value.comment
      }
    }
  }
}

resource "aws_glue_partition" "this" {
  for_each         = local.partitions
  database_name    = aws_glue_catalog_database.this.name
  table_name       = aws_glue_catalog_table.this[each.value.table].name
  partition_values = [each.value.cluster]

  storage_descriptor {
    location      = "s3://${var.clusters[each.value.cluster].bucket}/slurm/cluster=${each.value.cluster}/${local.tables[each.value.table].dir}/"
    input_format  = local.input
    output_format = local.output

    ser_de_info {
      serialization_library = local.serde
      parameters            = local.tables[each.value.table].params
    }

    dynamic "columns" {
      for_each = local.tables[each.value.table].columns
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }
}

# -----------------------------------------------------------------------------
# job_attempts — one row per attempt. An Athena view is a Glue table holding the
# view's SQL and columns in Presto's encoding.
# -----------------------------------------------------------------------------
locals {
  # Slurm writes 0, or 4294967294/5 (uint32 "unset"), for a time that never came:
  # a job cancelled before it started has no start. Those read as NULL.
  attempts_sql = <<-SQL
    SELECT j.cluster, j.job_key, j.job_id, j.case_name, j.cloud, t.instance_type,
           CAST(json_extract_scalar(a, '$.restart_cnt') AS bigint) AS restart_cnt,
           json_extract_scalar(a, '$.partition') AS "partition",
           json_extract_scalar(a, '$.user') AS user_name,
           json_extract_scalar(a, '$.account') AS account,
           json_extract_scalar(a, '$.name') AS job_name,
           json_format(json_extract(a, '$.state.current')) AS state,
           IF(CAST(json_extract_scalar(a, '$.time.submission') AS bigint) BETWEEN 1 AND 4294967293, from_unixtime(CAST(json_extract_scalar(a, '$.time.submission') AS bigint))) AS submit_time,
           IF(CAST(json_extract_scalar(a, '$.time.start') AS bigint) BETWEEN 1 AND 4294967293, from_unixtime(CAST(json_extract_scalar(a, '$.time.start') AS bigint))) AS start_time,
           IF(CAST(json_extract_scalar(a, '$.time.end') AS bigint) BETWEEN 1 AND 4294967293, from_unixtime(CAST(json_extract_scalar(a, '$.time.end') AS bigint))) AS end_time,
           CAST(json_extract_scalar(a, '$.time.elapsed') AS bigint) AS elapsed_s,
           CAST(json_extract_scalar(a, '$.allocation_nodes') AS bigint) AS nodes,
           CAST(json_extract_scalar(a, '$.allocation_nodes') AS bigint)
             * CAST(json_extract_scalar(a, '$.time.elapsed') AS bigint) AS node_seconds,
           json_extract_scalar(a, '$.nodes') AS node_list,
           json_format(a) AS attempt
    FROM "${var.database_name}"."jobs" j
    CROSS JOIN UNNEST(
      CAST(json_parse(j.sacct) AS array(json)),
      CAST(json_parse(j.instance_types) AS array(varchar))
    ) AS t(a, instance_type)
  SQL
  attempts_columns = [
    { name = "cluster", type = "varchar" },
    { name = "job_key", type = "varchar" },
    { name = "job_id", type = "varchar" },
    { name = "case_name", type = "varchar" },
    { name = "cloud", type = "varchar" },
    { name = "instance_type", type = "varchar" },
    { name = "restart_cnt", type = "bigint" },
    { name = "partition", type = "varchar" },
    { name = "user_name", type = "varchar" },
    { name = "account", type = "varchar" },
    { name = "job_name", type = "varchar" },
    { name = "state", type = "varchar" },
    { name = "submit_time", type = "timestamp(3)" },
    { name = "start_time", type = "timestamp(3)" },
    { name = "end_time", type = "timestamp(3)" },
    { name = "elapsed_s", type = "bigint" },
    { name = "nodes", type = "bigint" },
    { name = "node_seconds", type = "bigint" },
    { name = "node_list", type = "varchar" },
    { name = "attempt", type = "varchar" },
  ]
  presto_view = {
    originalSql = local.attempts_sql
    catalog     = "awsdatacatalog"
    schema      = var.database_name
    columns     = local.attempts_columns
  }
  hive_types = { varchar = "string", "timestamp(3)" = "timestamp" }
}

resource "aws_glue_catalog_table" "job_attempts" {
  database_name      = aws_glue_catalog_database.this.name
  name               = "job_attempts"
  table_type         = "VIRTUAL_VIEW"
  view_original_text = "/* Presto View: ${base64encode(jsonencode(local.presto_view))} */"
  view_expanded_text = "/* Presto View */"
  parameters         = { presto_view = "true", comment = "Presto View" }

  storage_descriptor {
    dynamic "columns" {
      for_each = local.attempts_columns
      content {
        name = columns.value.name
        type = lookup(local.hive_types, columns.value.type, columns.value.type)
      }
    }
  }

  depends_on = [aws_glue_catalog_table.this]
}

# -----------------------------------------------------------------------------
# Athena: a workgroup whose results go to a bucket of their own, kept a week.
# -----------------------------------------------------------------------------
resource "aws_s3_bucket" "results" {
  bucket = "climorc-athena-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
}

resource "aws_s3_bucket_public_access_block" "results" {
  bucket                  = aws_s3_bucket.results.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "results" {
  bucket = aws_s3_bucket.results.id
  rule {
    id     = "expire-query-results"
    status = "Enabled"
    filter {}
    expiration {
      days = var.results_expiry_days
    }
  }
}

resource "aws_athena_workgroup" "this" {
  name          = "climorc-job-history"
  description   = "Queries over climorc's Slurm job history"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = false
    bytes_scanned_cutoff_per_query     = var.bytes_scanned_cutoff

    result_configuration {
      output_location = "s3://${aws_s3_bucket.results.bucket}/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}
