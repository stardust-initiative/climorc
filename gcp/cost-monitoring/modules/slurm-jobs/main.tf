# Slurm workload-cost adapter — data plane (project scope, deploy once).
#
# One of the pluggable per-scheduler adapters (see shared/cost-monitoring/adapters/).
# The generic base (billing-export, budget) is workload-agnostic; this module adds
# Slurm per-job cost as BigQuery records: the epilog
# (shared/cost-monitoring/adapters/slurm/cost_epilog.sh) inserts one row per job into
# `job_costs`; `v_job_costs` prices it against `instance_prices` (from
# shared/cost-monitoring/instance_prices.csv). Reconciliation against the billing
# export is shipped as a view SQL to apply once the export is live (see README) —
# not created here so `apply` never depends on the auto-created export table.
# Non-Slurm clusters simply don't deploy this module.

terraform {
  required_version = ">= 1.5"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 5.0"
    }
  }
}

locals {
  job_costs_fqn = "${var.project_id}.${google_bigquery_dataset.cost.dataset_id}.job_costs"
  prices_fqn    = "${var.project_id}.${google_bigquery_dataset.cost.dataset_id}.instance_prices"
}

resource "google_bigquery_dataset" "cost" {
  project                    = var.project_id
  dataset_id                 = var.dataset
  location                   = var.dataset_location
  description                = "Per-job cost records + instance price reference (native cost monitoring)."
  delete_contents_on_destroy = false
  labels                     = var.labels
}

resource "google_bigquery_table" "job_costs" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.cost.dataset_id
  table_id            = "job_costs"
  deletion_protection = false
  description         = "Raw per-job facts written by the Slurm epilog; priced by v_job_costs."

  schema = jsonencode([
    { name = "job_id", type = "STRING" },
    { name = "cluster", type = "STRING" },
    { name = "cloud", type = "STRING" },
    { name = "partition", type = "STRING" },
    { name = "instance_type", type = "STRING" },
    { name = "user", type = "STRING" },
    { name = "job_name", type = "STRING" },
    { name = "state", type = "STRING" },
    { name = "start", type = "STRING" },
    { name = "end", type = "STRING" },
    { name = "elapsed_s", type = "INT64" },
    { name = "alloc_nodes", type = "INT64" },
    { name = "alloc_cpus", type = "INT64" },
    { name = "node_seconds", type = "INT64" },
    { name = "inserted_at", type = "TIMESTAMP" },
  ])
}

resource "google_bigquery_table" "instance_prices" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.cost.dataset_id
  table_id            = "instance_prices"
  deletion_protection = false
  description         = "Instance price reference; load from shared/cost-monitoring/instance_prices.csv."

  schema = jsonencode([
    { name = "cloud", type = "STRING" },
    { name = "region", type = "STRING" },
    { name = "instance_type", type = "STRING" },
    { name = "lifecycle", type = "STRING" },
    { name = "price_per_hour", type = "FLOAT64" },
    { name = "effective_date", type = "DATE" },
  ])
}

resource "google_bigquery_table" "v_job_costs" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.cost.dataset_id
  table_id            = "v_job_costs"
  deletion_protection = false
  description         = "Per-job cost: node-hours × newest on-demand rate per instance type."

  view {
    use_legacy_sql = false
    query          = <<-SQL
      SELECT
        j.*,
        COALESCE(p.price_per_hour, 0)                              AS unit_price,
        (j.node_seconds / 3600.0) * COALESCE(p.price_per_hour, 0)  AS est_cost
      FROM `${local.job_costs_fqn}` AS j
      LEFT JOIN (
        SELECT cloud, instance_type, lifecycle,
               ARRAY_AGG(price_per_hour ORDER BY effective_date DESC LIMIT 1)[OFFSET(0)] AS price_per_hour
        FROM `${local.prices_fqn}`
        GROUP BY cloud, instance_type, lifecycle
      ) AS p
      ON p.cloud = j.cloud AND p.instance_type = j.instance_type AND p.lifecycle = 'on-demand'
    SQL
  }

  depends_on = [google_bigquery_table.job_costs, google_bigquery_table.instance_prices]
}
