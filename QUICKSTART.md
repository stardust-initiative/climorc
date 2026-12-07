# Quickstart: from an empty clone to a running fleet

This guide takes you from **nothing** — a fresh `git clone`, no clusters, no
buckets, no sync — to a complete working setup:

- **3 clusters**: GCP prod (`cesm-euw4b`, europe-west4-b), AWS prod
  (`cesm-eun1b-prod`, eu-north-1b), GCP dev (europe-west4-b).
- **bucket-sync**: the Storage Transfer jobs that consolidate every cluster's
  output into one GCS bucket.
- **2 analysis workstations**: one on AWS, one on GCP.

It stitches together commands that are documented in depth elsewhere; each step
links to the authoritative doc. If you only want the reference, jump to
[docs/CONFIGURATION.md](docs/CONFIGURATION.md) (every config surface + variable)
and the per-cloud [aws/README.md](aws/README.md) / [gcp/README.md](gcp/README.md).

> **How this reads.** climorc keeps **no org identity in the repo**. You supply
> yours through a handful of gitignored files, driven by one prefix. Every step
> below names the exact file it touches, so the total amount of editing is
> visible up front — see [Every file you touch](#every-file-you-touch) at the end
> for the full recap.

Throughout, the running example uses prefix **`acme`**, GCP project
**`acme-cesm`**, and AWS account **`111122223333`**. Substitute your own.

---

## 0. Mental model (read once)

- **One tool.** Everything is the `climorc` **CLI** — both day-to-day use (ssh,
  status, workstations, syncs) and admin work (`climorc {aws,gcp} cluster` for
  lifecycle, `climorc {aws,gcp} image` for image builds, `climorc {aws,gcp}
  deploy-key`). `climorc --help` (and each sub-app's `--help`) is the full map.
- **One prefix.** `CLIMORC_PREFIX` (Terraform: `prefix`) drives
  every `{prefix}-*` name — buckets, state, secrets. Set it once per surface.
  The default is the deliberate placeholder `myorg`; bucket names are globally
  unique, so a forgotten prefix fails safely instead of colliding.
- **Copy-the-example everywhere.** Each config surface ships a tracked
  `*.example`; you `cp` it to the gitignored real name and edit. The CLI
  registries even fall back to the `.example`, so a fresh clone runs immediately
  with placeholder names.
- **Dependency order.** Images → clusters → (workstations + bucket-sync). AWS
  workstations need an existing cluster's VPC; GCP workstations need the
  workstation service account the cluster's Terraform creates; bucket-sync needs
  the source buckets the clusters create. So clusters come first.

---

## 1. Install the toolchain

Local CLIs climorc shells out to (see the Prerequisites sections of the per-cloud
READMEs for install commands and the reasons behind the version pins):

| For | Install |
|---|---|
| **Core** | Python **3.12+**, [uv](https://docs.astral.sh/uv/) |
| **AWS** | AWS CLI v2, SSM Session Manager plugin, `aws-parallelcluster` (`pcluster`), **Node.js (LTS)** — `pcluster` needs it for CDK synth |
| **GCP** | Google Cloud SDK (`gcloud`), **Cluster Toolkit (`gcluster`) ≥ 1.94.0**, Terraform ≥ 1.12.2, **Packer ≥ 1.15.3** |
| **Admin (both)** | Ansible (pulled in by `uv sync --group dev`); `terraform`, `packer` on PATH |

The gcluster **≥ 1.94.0** pin is a hard requirement (slurm-gcp 6.12 / Rocky 9 —
see [gcp/README.md](gcp/README.md)); Terraform ≥ 1.12.2 and Packer ≥ 1.15.3 are
its runtime floors. **Supported on Linux, macOS, and Windows via WSL2** (not
native Windows).

> **Skip the manual install:** once climorc itself is set up (step 2), run
> **`climorc doctor`** to see exactly what's missing (versions + auth, OS/arch-aware)
> and **`climorc doctor --fix`** to install it for you.

---

## 2. Clone and install climorc

```bash
git clone https://github.com/stardust-initiative/climorc.git
cd climorc
uv sync              # or: pip install -e .
climorc --help       # verify
climorc doctor       # check the toolchain from step 1 (add --fix to install what's missing)
```

---

## 3. Bootstrap each cloud account (one-time)

These are cloud-account prerequisites, not climorc config. Full commands live in
the READMEs — do them once per account.

**GCP** ([gcp/README.md](gcp/README.md) → Prerequisites):

`climorc gcp login` runs both logins for you; they are separate credentials that expire
independently, and `climorc doctor` checks each on its own line. Agents: see
**Credentials** in [AGENTS.md](AGENTS.md#credentials) before touching any of this.

```bash
climorc gcp login                              # = both commands below
gcloud auth login                              # gcloud CLI credentials
gcloud config set project acme-cesm
gcloud auth application-default login          # ADC for Terraform / Packer / bucket-sync
# Enable the required APIs (compute, file, storage, secretmanager, iam,
# cloudresourcemanager, serviceusage, servicenetworking, iap) — see the README.
gsutil mb -p acme-cesm -l europe-west4 gs://acme-tfstate   # Terraform state bucket
gsutil versioning set on gs://acme-tfstate
```

**AWS** ([aws/README.md](aws/README.md) → Prerequisites). A brand-new account with no
SSO or CI role yet: set those up first with
[docs/aws-account-bootstrap.md](docs/aws-account-bootstrap.md).

```bash
aws configure --profile acme                   # keys + region eu-north-1
# Create the Terraform state bucket (versioned, encrypted, public-access-blocked) —
# see the README for the full aws s3api sequence:
aws s3api create-bucket --bucket acme-tfstate --region eu-north-1 \
  --create-bucket-configuration LocationConstraint=eu-north-1 --profile acme
```

AWS also needs the ParallelCluster API IAM role referenced later as
`pcluster_role_arn`. If you use the repo's account bootstrap
(`aws/terraform/` — GitHub-OIDC runner role + IAM Identity Center admin), copy
its `terraform.tfvars.example` and apply it; otherwise create the role per the
AWS README. This is the one AWS step with a real account-IAM prerequisite.

**Deploy key (both clouds)** — the private CESM-mods repo the clusters clone at
runtime. Referenced by `secret_names` in the AWS tfvars, so store it **before**
deploying (see "Deploy Key Setup" in each README):

```bash
ssh-keygen -t ed25519 -f cesm-deploy-key -N ""   # add the .pub to the GitHub repo's deploy keys
climorc aws deploy-key create --file cesm-deploy-key   # → AWS Secrets Manager
climorc gcp deploy-key create --file cesm-deploy-key   # → GCP Secret Manager
```

> If you don't use CESM mods or ClickHouse observability yet, trim the
> `secret_names` list in the AWS tfvars (step 4) to only the secrets that exist —
> otherwise the cluster role grant fails on a missing secret.

---

## 4. Configure the repo (one-time, 3 files)

> This guide configures climorc in place, inside the checkout. To keep your
> configuration out of it instead (`~/.config/climorc`, or a config repo a team
> shares), run `climorc init` and see [docs/config-repo.md](docs/config-repo.md).

Copy the three global templates and set your prefix. Everything here is
gitignored — nothing org-specific is ever committed.

```bash
cp .env.example .env                       # CLI runtime config (CLIMORC_*)
cp clusters.yaml.example clusters.yaml     # cluster registry (CLI)
cp bucket-sync.yaml.example bucket-sync.yaml   # sync topology (CLI + Terraform)
```

Now set the prefix (and cloud identifiers) in each:

- **`.env`** — uncomment `CLIMORC_PREFIX=acme`. Set `CLIMORC_AWS_DEFAULT_PROFILE=acme`
  if you use a named profile, and `CLIMORC_GCP_PROJECT=acme-cesm` for image builds.
  `.env` is the single home for the admin knobs the CLI injects into
  ansible/gcluster/packer. The default `clusters.yaml`/`bucket-sync.yaml` already
  describe exactly the fleet this guide deploys, so you can leave them as-is and
  let `{prefix}` resolve to your names.
- **`clusters.yaml`** — keep as-is to mirror this repo's clusters, or edit
  regions/names. (`{prefix}` resolves from `CLIMORC_PREFIX`.)
- **`bucket-sync.yaml`** — set `project:` to `acme-cesm`; the `jobs:` map already
  matches the fleet below.

Reference: [docs/CONFIGURATION.md](docs/CONFIGURATION.md) documents every
variable and the four surfaces; `.env.example` documents every `CLIMORC_*`.

---

## 5. Build the cluster images

Images are baked once with Packer and reused by every cluster of that cloud.
Build both clouds (GCP prod + dev share the EU image):

```bash
climorc gcp image build             # GCP EU Slurm image (family gcp.image_family)
climorc aws image build             # AWS CESM AMI  → note the resulting ami-... id
```

- GCP reads the project from `CLIMORC_GCP_PROJECT` (your `.env`, else `gcloud
  config`) and publishes to the `gcp.image_family` family (default `cesm-slurm-rocky9`);
  clusters boot from that family automatically. Build the US image with `climorc gcp image build --zone
  us-central1-b`.
- AWS prints an **AMI id** — copy it; you paste it into the AWS deployment tfvars
  in the next step (`custom_ami_id`).
- To skip the observability agent in the image: `climorc gcp image build
  --no-observability`.

(Raw Packer equivalents are in the per-cloud READMEs under "Build the CESM Image".)

---

## 6. Deploy the clusters

Each deployment has its own directory under
`{aws,gcp}/terraform/cesm-hpc/deployments/<region-zone>-<env>/` with a
`terraform.tfvars.example` to copy and a `backend.tf` for remote state. Author
the tfvars, then run the single `climorc … cluster deploy` command, which chains
Terraform / `gcluster` + Ansible.

> **These are reference deployments, not required structure.** The directories
> that ship in this repo (`eu-north-1b-*`, `europe-west4-b-*`, `us-central1-b-*`)
> are a worked, known-good fleet — one AWS region and two GCP regions, each with
> a prod and (mostly) a dev. You are not expected to adopt those regions. Deploy
> the ones you want, delete the ones you don't, and add your own by copying the
> nearest match: see [docs/new-deployment.md](docs/new-deployment.md). The
> directory name is just a label; the **alias** in `clusters.yaml` is what
> `climorc` addresses.

> **State backend — nothing to do.** Terraform backends can't interpolate
> variables, so each root's tracked `backend.tf` holds only the state key/prefix
> and the bucket is passed at init time. `climorc … cluster deploy` derives it
> from `CLIMORC_PREFIX` (`acme-tfstate`) and passes
> `-backend-config=bucket=…` automatically, and so does `climorc tf` for the
> roots that are not clusters (`bucket-sync`, the cost roots). See
> [docs/CONFIGURATION.md](docs/CONFIGURATION.md#terraform-backends).

### 6a. GCP prod (`cesm-euw4b`)

```bash
cd gcp/terraform/cesm-hpc/deployments/europe-west4-b-prod
cp terraform.tfvars.example terraform.tfvars
# edit: project_id=acme-cesm, region/zone, deployment_name=cesm-euw4b,
#       network_name, service_account_name, workstation_service_account_name
#       (gcs_data_bucket stays "{prefix}-model-data-euw4" — climorc resolves it)
cd -                                  # back to repo root
climorc gcp cluster deploy euw4       # terraform apply → gcluster create/deploy → Ansible (~10–15 min)
```

### 6b. AWS prod (`cesm-eun1b-prod`)

```bash
cd aws/terraform/cesm-hpc/deployments/eu-north-1b-prod
cp terraform.tfvars.example terraform.tfvars
# edit: aws_profile=acme, aws_region=eu-north-1,
#       pcluster_role_arn=arn:aws:iam::111122223333:role/PCAPIUserRole-...,
#       cluster_name=cesm-eun1b-prod,
#       custom_ami_id=ami-...   ← the AMI id from step 5
#       secret_names=[...]      ← only secrets that exist (see step 3 note)
#       (bucket + key names compose from CLIMORC_PREFIX — nothing to set)
cd -
climorc aws cluster deploy eun1       # terraform apply (review the plan) → Ansible over SSM
```

> **AWS FSx note.** The first S3↔Lustre metadata import can time out on a
> populated bucket (`aws_fsx_data_repository_association` "timeout while waiting
> for state to become AVAILABLE"). It usually finishes minutes later — just
> **re-run `climorc aws cluster deploy eun1`** (Terraform is idempotent), or run
> only `climorc aws cluster configure eun1` if just the Ansible step was skipped.
> Details in [docs/cluster-create.md](docs/cluster-create.md).

### 6c. GCP dev (ephemeral)

```bash
cd gcp/terraform/cesm-hpc/deployments/europe-west4-b-dev
cp terraform.tfvars.example terraform.tfvars
# edit: project_id, deployment_name=cesm-euw4b-dev, service/workstation SA names;
#       create_vpc=true keeps it isolated from prod (gcs_data_bucket is templated)
cd -
climorc gcp cluster deploy euw4-dev   # reuses the EU image; ends in Ansible for the dev controller
```

### Confirm each cluster is ready

Per [docs/cluster-create.md](docs/cluster-create.md), SSH in and check:

```bash
climorc gcp cesm ssh --cluster euw4   # or: climorc aws cesm ssh --cluster eun1 / --cluster euw4-dev
# on the head node / controller:
sinfo                                 # partitions present, default marked with *
df -h /shared && mount | grep -i lustre       # shared Lustre mounted
which sync-cesm-data apply-cesm-mods cluster-teardown-check   # helpers on PATH
echo "$CESM_OUTPUT_BUCKET"            # cluster's own bucket set
ls /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts/create_newcase   # CESM present
```

Status any time from your laptop: `climorc {aws,gcp} cesm status`.

---

## 7. Configure bucket-sync

bucket-sync creates Google Storage Transfer jobs that pull each cluster's
`output/runs/` into the central GCS EU bucket (`acme-model-data-euw4`). It's
created by `climorc tf apply bucket-sync`; `climorc bucket-sync` only
triggers/monitors the jobs it creates. Run it **after** the clusters exist,
since it reads their source buckets. Full doc: [bucket-sync/README.md](bucket-sync/README.md).

```bash
# bucket-sync.yaml (repo root) is already copied from step 4 — confirm project + jobs.
mkdir -p terraform/bucket-sync        # in your config root
cat > terraform/bucket-sync/terraform.tfvars <<'TFVARS'
prefix      = "acme"
project_id  = "acme-cesm"
aws_profile = "acme"
TFVARS
climorc tf plan bucket-sync
climorc tf apply bucket-sync          # needs BOTH clouds' creds (GCP ADC + AWS profile)
```

This provisions one transfer job per entry in `bucket-sync.yaml` (the shipped set
is `aws-eun1b-prod`, `aws-eun1b-dev`, `gcp-usc1b-prod`, `gcp-usc1b-dev`,
`gcp-euw4b-dev`), an AWS read-only IAM user + key in GCP Secret Manager, and the
destination bindings. The EU prod cluster writes straight to the sink, so it has
no job. Trim `jobs:` to the clusters you actually run.

Trigger and watch on demand:

```bash
climorc bucket-sync list
climorc bucket-sync run gcp-euw4b-dev -m      # trigger and monitor to completion
```

---

## 8. Launch the workstations

Analysis workstations are pure CLI — no image build, no tfvars. One on each cloud.

**AWS** (needs the prod cluster from 6b — it derives VPC/subnet from it and mounts
`acme-cesm-data` automatically):

```bash
climorc aws ws launch                 # defaults to <username>-ws; --cluster/-c selects the cluster
climorc aws ws ssh                    # SSH via SSM
climorc aws ws code                   # VS Code Remote (needs an SSH key)
climorc aws ws stop                   # preserves data, stops billing;  destroy to delete
```

**GCP** (needs the workstation service account the cluster Terraform created in
6a; does not need the cluster running to launch):

```bash
climorc gcp ws launch                 # Ubuntu VM, gcsfuse-mounts acme-model-data-usc1
climorc gcp ws ssh
climorc gcp ws ssh --controller       # hop to the cluster controller over IAP instead
climorc gcp ws stop
```

Both mount a default bucket at launch; add more on demand with
`climorc {aws,gcp} ws mount <bucket>`. Full flag reference:
[aws/README.md](aws/README.md) / [gcp/README.md](gcp/README.md).

---

## You're up

You now have three clusters, consolidated output via bucket-sync, and a
workstation in each cloud. From here scientists create cases, build, submit, and
`sync-cesm-data` on their own schedule — see the per-cloud READMEs and, for a
full first-run validation, [docs/aws-e2e-test.md](docs/aws-e2e-test.md) /
[docs/gcp-e2e-test.md](docs/gcp-e2e-test.md). To bring a cluster down safely,
follow [docs/cluster-teardown.md](docs/cluster-teardown.md).

---

## Every file you touch

The complete editing footprint for the fleet above — this is the "how much work
is onboarding" answer:

| # | File (gitignored) | From template | Set |
|---|---|---|---|
| 1 | `.env` | `.env.example` | `CLIMORC_PREFIX`, AWS profile, GCP project |
| 2 | `clusters.yaml` | `clusters.yaml.example` | (keep defaults, or edit regions) |
| 3 | `bucket-sync.yaml` | `bucket-sync.yaml.example` | `project:`, `jobs:` |
| 4 | `gcp/.../europe-west4-b-prod/terraform.tfvars` | `.example` | project, buckets, SAs |
| 5 | `aws/.../eu-north-1b-prod/terraform.tfvars` | `.example` | role ARN, AMI id, buckets, secrets |
| 6 | `gcp/.../europe-west4-b-dev/terraform.tfvars` | `.example` | project, buckets, SAs |
| 7 | `bucket-sync/terraform.tfvars` | `.example` | prefix, project, profile |

Plus one-time, outside the repo: cloud auth, two state buckets, and the deploy
key stored in both secret managers. Files 1–3 are shared by everything; the rest
scale with the number of deployments (roughly a tfvars + a backend line per
cluster). The pattern is always the same — copy the `.example`, set the prefix,
fill the account IDs.
