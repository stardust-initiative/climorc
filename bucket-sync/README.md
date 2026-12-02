# Bucket Sync

Consolidates CESM **run output** from every non-EU cluster into the single GCS EU data
bucket (`{prefix}-model-data-euw4`), so all model output is reachable from one place
regardless of which cloud/region produced it. Each source cluster's runs land under a
distinctly-named prefix (`output/runs-<provider>-<alias>-<env>/`) to avoid collisions.

Implemented with **Google Storage Transfer Service** (STS) — there is no long-running
service or head-node cron. AWS S3 sources are read via a dedicated read-only IAM user whose
key is stored in GCP Secret Manager; GCS sources are read directly by the STS service agent.

```
AWS  s3://{prefix}-cesm-data/output/runs/          ─┐ (IAM read-only user,
AWS  s3://{prefix}-model-data-eun1-dev/...          │  key in Secret Manager)
GCP  gs://{prefix}-model-data-usc1/output/runs/     ├─ STS transfer jobs ─→ gs://{prefix}-model-data-euw4/
GCP  gs://{prefix}-model-data-usc1-dev/...          │   (every 3h, staggered)    output/runs-<job>/
GCP  gs://{prefix}-model-data-euw4-dev/...          ─┘
```

## Topology lives in `bucket-sync.yaml`

The sync jobs are **your topology, not the tool's**, so they live in an external registry:
`bucket-sync.yaml` (gitignored) with `bucket-sync.yaml.example` shipped as the template
(repo root). Resolution: `$CLIMORC_BUCKET_SYNC_FILE` → `bucket-sync.yaml` →
`bucket-sync.yaml.example`. Copy the example, set `CLIMORC_PREFIX` (so `{prefix}-*` buckets
resolve to your real names) and `project`, and edit the `jobs:` map for your clusters.

This **one file drives both sides** so job definitions live in exactly one place:

- this Terraform `yamldecode`s it to **create** the STS transfer jobs, and
- `climorc bucket-sync` reads it to **trigger/monitor** those jobs.

Each job entry is `{cloud: aws|gcs, source_bucket, dest_prefix, minute}`, keyed by an alias.
The alias is the job's stable identity: Terraform names each job `transferJobs/<prefix>-<alias>`
(a stable custom name), so the CLI derives the job reference from the alias — no GCP-assigned
numeric IDs are stored anywhere.

> **If a run fails, check the job exists before touching IAM.** gcloud usually
> reports a missing job clearly, but it has also returned a permission-flavoured
> 403 (`USER_PROJECT_DENIED`, "grant `serviceusage.serviceUsageConsumer`") for the
> same situation — sending you to IAM when the job was simply absent or recreated
> under a different name (issue #205). `climorc bucket-sync run` now checks and
> says which it is; `climorc bucket-sync list --check` reports it up front.

## Sync jobs (the shipped example)

Each job copies `output/runs/` from its source bucket into a per-job prefix on the EU
bucket, on a recurring 3-hour schedule (base 02:00 UTC), staggered 10 minutes apart.

| Job (alias) | Source | Destination prefix |
|---|---|---|
| `aws-eun1b-prod` | `s3://{prefix}-cesm-data` | `output/runs-aws-eun1b-prod/` |
| `aws-eun1b-dev`  | `s3://{prefix}-model-data-eun1-dev` | `output/runs-aws-eun1b-dev/` |
| `gcp-usc1b-prod` | `gs://{prefix}-model-data-usc1` | `output/runs-gcp-usc1b-prod/` |
| `gcp-usc1b-dev`  | `gs://{prefix}-model-data-usc1-dev` | `output/runs-gcp-usc1b-dev/` |
| `gcp-euw4b-dev`  | `gs://{prefix}-model-data-euw4-dev` | `output/runs-gcp-euw4b-dev/` |

(The EU prod cluster writes straight to the destination bucket, so it needs no sync job.)

## What Terraform creates

- **STS transfer jobs** — one per job in `bucket-sync.yaml` (`google_storage_transfer_job`),
  each with the stable custom name `transferJobs/<prefix>-<alias>`.
- **AWS IAM** — a read-only user (`cesm-s3-sync-reader`) with `s3:GetObject`/`s3:ListBucket`
  on the S3 source buckets, plus an access key.
- **Secret Manager** — the AWS access key stored as JSON in `cesm-s3-sync-aws-credentials`.
- **Destination IAM** — grants the STS service agent `objectAdmin` + `legacyBucketReader`
  on the EU destination bucket.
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
- AWS: the CLI profile named by `aws_profile`, region `eu-north-1`

State is stored in GCS: `backend.tf` holds the state prefix, and the bucket is
passed at init time (this root is applied by hand, not through the CLI):

```bash
terraform -chdir=bucket-sync init -backend-config=bucket=<your-tfstate-bucket>
```

## Deploy

Set the inputs in a gitignored `terraform.tfvars` (copy the shipped example) —
`prefix`, `project_id`, and `aws_profile`. `project_id` should match the
`project` in your `bucket-sync.yaml`, and `prefix` the one your buckets use.

```bash
cd bucket-sync
cp terraform.tfvars.example terraform.tfvars   # then edit: prefix, project_id, aws_profile
terraform init -backend-config=backend.hcl
terraform plan
terraform apply
```

## Triggering & monitoring (climorc CLI)

STS jobs run on their schedule, but you can trigger a run on demand and watch it:

```bash
climorc bucket-sync list                  # list configured sync jobs
climorc bucket-sync run aws-eun1b-prod    # trigger a job now
climorc bucket-sync run aws-eun1b-prod -m # trigger and monitor to completion
```

## Variables

| Variable | Default | Description |
|---|---|---|
| `project_id` | _(required)_ | GCP project ID (matches `project` in `bucket-sync.yaml`) |
| `prefix` | `myorg` | Org prefix for `{prefix}-*` names and job names (mirrors `CLIMORC_PREFIX`) |
| `gcs_data_bucket` | _(from registry `dest_bucket`)_ | Destination GCS bucket (EU); empty composes it from `bucket-sync.yaml` |
| `aws_credentials_secret_id` | `cesm-s3-sync-aws-credentials` | Secret Manager name for the AWS key JSON |
| `aws_region` | `eu-north-1` | Region of the S3 source buckets |
| `aws_profile` | `myorg` | AWS CLI profile |
| `schedule_hours` | `3` | Fallback sync interval in hours (registry `interval_hours` wins) |

## Outputs

| Output | Description |
|---|---|
| `aws_sync_job_names` | STS job names for the AWS S3 → GCS EU syncs |
| `gcs_sync_job_names` | STS job names for the GCS → GCS EU syncs |
| `aws_credentials_secret_id` | Secret Manager secret holding the AWS credentials |
| `aws_iam_user` | The AWS IAM user created for S3 read access |
