# Bucket Sync

Consolidates CESM **run output** from every cluster into a single central GCS data
bucket (the sink, `dest_bucket:` in `bucket-sync.yaml`), so all model output is reachable from one place
regardless of which cloud/region produced it. Each source cluster's runs land under a
distinctly-named prefix (`output/runs-<provider>-<alias>-<env>/`) to avoid collisions.

Implemented with **Google Storage Transfer Service** (STS) — there is no long-running
service or head-node cron. AWS S3 sources are read via a dedicated read-only IAM user whose
key is stored in GCP Secret Manager; GCS sources are read directly by the STS service agent.

```
AWS  s3://{prefix}-<bucket>/output/runs/   ─┐ (IAM read-only user,
AWS  s3://{prefix}-<bucket>/...             │  key in Secret Manager)
GCP  gs://{prefix}-<bucket>/output/runs/    ├─ STS transfer jobs ─→ gs://{prefix}-<sink-bucket>/
GCP  gs://{prefix}-<bucket>/...            ─┘   (every 3h, staggered)    output/runs-<job>/
```

## Topology lives in `bucket-sync.yaml`

The sync jobs are **your topology, not the tool's**, so they live in an external registry:
`bucket-sync.yaml` in your config root, with `bucket-sync.yaml.example` (climorc's root)
shipped as a placeholder template that is never loaded. Resolution:
`$CLIMORC_BUCKET_SYNC_FILE` → `bucket-sync.yaml`. Sync is explicit: a cluster's bucket
is synced only if a job names it. The CLI writes the file for you:

```bash
climorc bucket-sync init --sink "{prefix}-model-data"   # sink, project, schedule
climorc bucket-sync job add <cluster-alias>             # sync a cluster's data bucket
climorc bucket-sync job add <alias> --dest-bucket "{prefix}-team-b"   # into another bucket
climorc bucket-sync job remove <job>
climorc tf apply bucket-sync                            # create/update the transfer jobs
```

This **one file drives both sides** so job definitions live in exactly one place:

- this Terraform `yamldecode`s it to **create** the STS transfer jobs, and
- `climorc bucket-sync` reads it to **trigger/monitor** those jobs.

Each job entry is `{cloud: aws|gcs, source_bucket, dest_prefix}`, keyed by an alias, with
two optional keys: `dest_bucket` (default: the top-level sink) and `minute` (default: 10
minutes apart, in alias order).
The alias is the job's stable identity: Terraform names each job `transferJobs/<prefix>-<alias>`
(a stable custom name), so the CLI derives the job reference from the alias — no GCP-assigned
numeric IDs are stored anywhere.

> **If a run fails, check the job exists before touching IAM.** gcloud usually
> reports a missing job clearly, but it has also returned a permission-flavoured
> 403 (`USER_PROJECT_DENIED`, "grant `serviceusage.serviceUsageConsumer`") for the
> same situation — sending you to IAM when the job was simply absent or recreated
> under a different name (issue #205). `climorc bucket-sync run` now checks and
> says which it is; `climorc bucket-sync list --check` reports it up front.

## Sync jobs

Each job copies `output/runs/` from its source bucket into a per-job prefix on its
destination (the sink unless the job names its own `dest_bucket`), on a recurring schedule
(`interval_hours`, default 3, from `start_hour`, default 02:00 UTC), staggered by each
job's `minute`. A typical job set, one per cluster bucket:

| Job (alias) | Source | Destination prefix |
|---|---|---|
| `aws-<cluster>` | `s3://{prefix}-<bucket>` | `output/runs-aws-<cluster>/` |
| `gcp-<cluster>` | the cluster's bucket (`gs://{prefix}-model-data-<alias>`) | `output/runs-gcp-<cluster>/` |

(A cluster whose data bucket is the sink itself writes there directly and needs no job.)

## What Terraform creates

- **STS transfer jobs** — one per job in `bucket-sync.yaml` (`google_storage_transfer_job`),
  each with the stable custom name `transferJobs/<prefix>-<alias>`.
- **AWS IAM** — a read-only user (`cesm-s3-sync-reader`) with `s3:GetObject`/`s3:ListBucket`
  on the S3 source buckets, plus an access key.
- **Secret Manager** — the AWS access key stored as JSON in `cesm-s3-sync-aws-credentials`.
- **Destination IAM** — grants the STS service agent `objectAdmin` + `legacyBucketReader`
  on the destination (sink) bucket.
- Enables the `storagetransfer` and `secretmanager` APIs.

> **Source GCS read access is *not* managed here.** Read bindings on the GCS *source*
> buckets are granted by the cluster storage module
> (`gcp/terraform/cesm-hpc/modules/storage`), co-located with each bucket so a recreated
> bucket is born with the binding and bucket-sync never loses source access (issue #93).
> This module only manages the destination (sink) bindings.

> **Applying the stable-name change recreates the jobs.** The transfer jobs are named from
> the alias (`transferJobs/<prefix>-<alias>`); on a first apply over previously auto-named
> jobs, Terraform destroys the old jobs and creates the custom-named ones. Transfer jobs are
> just recurring schedules — **no data is moved or lost on recreate**; the next scheduled run
> resumes normally.

## Prerequisites

Because it spans both clouds, `terraform apply` needs **both** sets of credentials:

- GCP: `gcloud auth application-default login` (your sync `project`)
- AWS: the CLI profile named by `aws_profile`, in the region of the S3 source buckets

State is stored in GCS: `backend.tf` holds the state prefix, and `climorc tf`
passes the bucket (`{prefix}-tfstate`) at init, as cluster deploys do.

## Deploy

Set the inputs in `terraform/bucket-sync/terraform.tfvars` in your config root (the
shipped `terraform.tfvars.example` lists them): `prefix`, `project_id`, and
`aws_profile`. `project_id` should match the `project` in your `bucket-sync.yaml`, and
`prefix` the one your buckets use. climorc fills in the path to `bucket-sync.yaml`.

```bash
climorc tf plan bucket-sync
climorc tf apply bucket-sync
```

## Triggering & monitoring (climorc CLI)

STS jobs run on their schedule, but you can trigger a run on demand and watch it:

```bash
climorc bucket-sync list                  # list configured sync jobs
climorc bucket-sync run <job>             # trigger a job now
climorc bucket-sync run <job> -m          # trigger and monitor to completion
```

## Variables

| Variable | Default | Description |
|---|---|---|
| `project_id` | _(required)_ | GCP project ID (matches `project` in `bucket-sync.yaml`) |
| `prefix` | `myorg` | Org prefix for `{prefix}-*` names and job names (mirrors `CLIMORC_PREFIX`) |
| `gcs_data_bucket` | _(from registry `dest_bucket`)_ | Destination (sink) GCS bucket; empty composes it from `bucket-sync.yaml` |
| `aws_credentials_secret_id` | `cesm-s3-sync-aws-credentials` | Secret Manager name for the AWS key JSON |
| `aws_region` | _(required; `climorc tf` fills it)_ | Region of the S3 source buckets, from the default AWS cluster in `clusters.yaml` |
| `aws_profile` | `myorg` | AWS CLI profile |
| `schedule_hours` | `3` | Fallback sync interval in hours (registry `interval_hours` wins) |

## Outputs

| Output | Description |
|---|---|
| `aws_sync_job_names` | STS job names for the AWS S3 → GCS sink syncs |
| `gcs_sync_job_names` | STS job names for the GCS → GCS sink syncs |
| `aws_credentials_secret_id` | Secret Manager secret holding the AWS credentials |
| `aws_iam_user` | The AWS IAM user created for S3 read access |
