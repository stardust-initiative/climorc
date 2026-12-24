# =============================================================================
# Job history — BigQuery external tables over the Slurm accounting data each
# cluster keeps in its data bucket (shared/scripts/job_records.py;
# docs/observability.md):
#
#   gs://<bucket>/slurm/cluster=<cluster>/jobs/<first submit UTC>_<job id>.json
#   gs://<bucket>/slurm/cluster=<cluster>/node-events/<YYYY-MM-DD>.json
#
# The files outlive their cluster, and so do these tables: this root is long-lived
# and holds metadata only. Nothing runs; a query is billed by the bytes it reads
# (the first TB a month is free).
#
# An external table reads only buckets in its dataset's location, so there is one
# dataset per location the clusters' buckets are in: EU for europe-*, US for us-*,
# the region itself elsewhere. Each holds:
#   jobs          one row per job: identity columns, `sacct` = the job's
#                 `sacct --json` objects (every attempt and step) as JSON
#   job_attempts  view: one row per attempt, with the fields cost needs
#   node_events   one row per `sacctmgr show event` row
# =============================================================================

locals {
  multi_region = { "europe" = "EU", "us" = "US" }
  location_of = {
    for name, c in var.clusters :
    name => lookup(local.multi_region, split("-", c.region)[0], c.region)
  }
  locations = toset(values(local.location_of))
  datasets = {
    for loc in local.locations : loc => "${var.dataset_prefix}_${lower(replace(loc, "-", "_"))}"
  }
  uris = {
    for loc in local.locations : loc => {
      jobs        = [for name, c in var.clusters : "gs://${c.bucket}/slurm/cluster=${name}/jobs/*" if local.location_of[name] == loc]
      node_events = [for name, c in var.clusters : "gs://${c.bucket}/slurm/cluster=${name}/node-events/*" if local.location_of[name] == loc]
    }
  }

  job_schema = [
    { name = "job_key", type = "STRING", description = "<cluster>/<job id>/<first submit UTC>: unique for good" },
    { name = "cluster", type = "STRING", description = "climorc cluster name" },
    { name = "cloud", type = "STRING", description = "aws or gcp" },
    { name = "job_id", type = "STRING", description = "Slurm job id (restarts when a cluster is recreated)" },
    { name = "submit", type = "TIMESTAMP", description = "First submit" },
    { name = "case", type = "STRING", description = "CESM case (CASE in env_case.xml), if any" },
    { name = "attempts", type = "INT64", description = "Number of attempts (a requeue adds one)" },
    { name = "instance_types", type = "STRING", mode = "REPEATED", description = "Each attempt's machine type, in sacct's order" },
    { name = "sacct", type = "JSON", description = "sacct --json job objects, one per attempt" },
  ]
  event_schema = [
    { name = "cluster", type = "STRING", description = "climorc cluster name" },
    { name = "slurm_cluster", type = "STRING", description = "Slurm's cluster name" },
    { name = "cluster_nodes", type = "STRING", description = "" },
    { name = "node_name", type = "STRING", description = "Empty for cluster events" },
    { name = "time_start", type = "STRING", description = "UTC" },
    { name = "time_end", type = "STRING", description = "UTC; Unknown while open" },
    { name = "duration", type = "STRING", description = "" },
    { name = "event", type = "STRING", description = "Node or Cluster" },
    { name = "state", type = "STRING", description = "" },
    { name = "state_raw", type = "STRING", description = "" },
    { name = "reason", type = "STRING", description = "" },
    { name = "user", type = "STRING", description = "" },
    { name = "tres", type = "STRING", description = "" },
  ]
}

resource "google_bigquery_dataset" "this" {
  for_each    = local.datasets
  dataset_id  = each.value
  location    = each.key
  description = "Slurm job history of every climorc cluster whose data bucket is in ${each.key}"
}

resource "google_bigquery_table" "jobs" {
  for_each            = local.datasets
  dataset_id          = google_bigquery_dataset.this[each.key].dataset_id
  table_id            = "jobs"
  deletion_protection = false # metadata only: the data stays in the buckets
  schema              = jsonencode(local.job_schema)

  external_data_configuration {
    source_format         = "NEWLINE_DELIMITED_JSON"
    source_uris           = local.uris[each.key].jobs
    autodetect            = false
    ignore_unknown_values = true
  }
}

resource "google_bigquery_table" "node_events" {
  for_each            = local.datasets
  dataset_id          = google_bigquery_dataset.this[each.key].dataset_id
  table_id            = "node_events"
  deletion_protection = false
  schema              = jsonencode(local.event_schema)

  external_data_configuration {
    source_format         = "NEWLINE_DELIMITED_JSON"
    source_uris           = local.uris[each.key].node_events
    autodetect            = false
    ignore_unknown_values = true
  }
}

resource "google_bigquery_table" "job_attempts" {
  for_each            = local.datasets
  dataset_id          = google_bigquery_dataset.this[each.key].dataset_id
  table_id            = "job_attempts"
  deletion_protection = false

  view {
    use_legacy_sql = false
    # Slurm writes 0, or 4294967294/5 (uint32 "unset"), for a time that never came:
    # a job cancelled before it started has no start. Those read as NULL.
    query = <<-SQL
      SELECT j.cluster, j.job_key, j.job_id, j.`case` AS case_name, j.cloud,
             j.instance_types[SAFE_OFFSET(i)] AS instance_type,
             INT64(a.restart_cnt) AS restart_cnt,
             JSON_VALUE(a.`partition`) AS `partition`,
             JSON_VALUE(a.user) AS user_name,
             JSON_VALUE(a.account) AS account,
             JSON_VALUE(a.name) AS job_name,
             TO_JSON_STRING(a.state.current) AS state,
             IF(INT64(a.time.submission) BETWEEN 1 AND 4294967293, TIMESTAMP_SECONDS(INT64(a.time.submission)), NULL) AS submit_time,
             IF(INT64(a.time.start) BETWEEN 1 AND 4294967293, TIMESTAMP_SECONDS(INT64(a.time.start)), NULL) AS start_time,
             IF(INT64(a.time.`end`) BETWEEN 1 AND 4294967293, TIMESTAMP_SECONDS(INT64(a.time.`end`)), NULL) AS end_time,
             INT64(a.time.elapsed) AS elapsed_s,
             INT64(a.allocation_nodes) AS nodes,
             INT64(a.allocation_nodes) * INT64(a.time.elapsed) AS node_seconds,
             JSON_VALUE(a.nodes) AS node_list,
             a AS attempt
      FROM `${var.project_id}.${each.value}.jobs` AS j,
           UNNEST(JSON_QUERY_ARRAY(j.sacct)) AS a WITH OFFSET AS i
    SQL
  }

  depends_on = [google_bigquery_table.jobs]
}
