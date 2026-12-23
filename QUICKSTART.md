# Quickstart: from an empty clone to a running fleet

This guide takes you from **nothing** — a fresh `git clone`, no clusters, no
buckets, no sync — to a complete working setup:

- **3 clusters**: a GCP prod cluster, an AWS prod cluster and a GCP dev
  cluster, each in a region/zone you choose.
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
- **Generated, not copied.** `climorc init` writes your config root and
  `climorc clusters add` writes each cluster entry. The tracked `*.example` files
  are reference templates only; climorc never loads them.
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
gsutil mb -p acme-cesm -l <region> gs://acme-tfstate   # Terraform state bucket
gsutil versioning set on gs://acme-tfstate
```

**AWS** ([aws/README.md](aws/README.md) → Prerequisites). A brand-new account with no
SSO or CI role yet: set those up first with
[docs/aws-account-bootstrap.md](docs/aws-account-bootstrap.md).

```bash
aws configure --profile acme                   # keys + region <region>
# Create the Terraform state bucket (versioned, encrypted, public-access-blocked) —
# see the README for the full aws s3api sequence:
aws s3api create-bucket --bucket acme-tfstate --region <region> \
  --create-bucket-configuration LocationConstraint=<region> --profile acme
```

AWS also needs the ParallelCluster API stack (`ParallelClusterApi`), one per region:
after `climorc clusters add`, `climorc tf apply aws-pcluster-api-<region>` creates it.
Terraform reads its user role from the stack, so you never copy the ARN. If you use the repo's account bootstrap
(`aws/terraform/` — GitHub-OIDC runner role + IAM Identity Center admin), copy
its `terraform.tfvars.example` and apply it; otherwise create the role per the
AWS README. This is the one AWS step with a real account-IAM prerequisite.

**Deploy key (both clouds)** — the private CESM-mods repo the clusters clone at
runtime. AWS head nodes may read it because climorc derives their secret list from
`cesm_mods`, so store it **before**
deploying (see "Deploy Key Setup" in each README):

```bash
ssh-keygen -t ed25519 -f cesm-deploy-key -N ""   # add the .pub to the GitHub repo's deploy keys
climorc aws deploy-key create --file cesm-deploy-key   # → AWS Secrets Manager
climorc gcp deploy-key create --file cesm-deploy-key   # → GCP Secret Manager
```

> The secrets an AWS head node may read are derived from the `cesm_mods` deploy keys.
> Add others with `secrets: [<name>]` on the entry.

---

## 4. Configure climorc (one-time)

Your configuration lives in a config root, outside the checkout:
`~/.config/climorc` by default, or a directory you name (for a config repo a team
shares, see [docs/config-repo.md](docs/config-repo.md)). Nothing org-specific is
ever committed to climorc.

```bash
climorc gcp init --prefix acme --project acme-cesm        # GCP: prefix + project, then checks
climorc aws init --prefix acme --profile acme --region <region>   # AWS: prefix + profile, then checks
```

Each writes `.env`, `.env.local` and `clusters.yaml` if they don't exist yet, records the
cloud-wide settings, and checks (read-only) what a first deploy needs: credentials, the
`<prefix>-tfstate` state bucket and, on AWS, the ParallelCluster API stack. A missing
piece is printed with the command that creates it. (`climorc init` alone writes the
files and asks for the prefix.)

- **`clusters.yaml`** starts with only your prefix and project. Clusters are added
  in step 6, one `climorc clusters add` per cluster, composed from what the zone
  actually offers. `clusters.yaml.example` is a reference for the shape and every
  option; climorc never reads it.
- **`.env`** holds the admin knobs, all commented out. Set
  `CLIMORC_AWS_DEFAULT_PROFILE=acme` if you use a named AWS profile. Region and
  zone defaults come from your default cluster in `clusters.yaml`.
- **`bucket-sync.yaml`** is only needed for step 7. Write it once your clusters
  exist (`bucket-sync.yaml.example` is a reference for the shape).

Reference: [docs/CONFIGURATION.md](docs/CONFIGURATION.md) documents every
variable and the four surfaces; `.env.example` documents every `CLIMORC_*`.

---

## 5. Build the cluster images

Images are baked once with Packer and reused by every cluster of that cloud.
Build both clouds (GCP clusters in one region share an image):

```bash
climorc gcp image build             # GCP Slurm image (family gcp.image_family)
climorc aws image build             # AWS CESM AMI  → note the resulting ami-... id
```

- GCP reads the project from `CLIMORC_GCP_PROJECT` (your `.env`, else `gcloud
  config`) and publishes to the `gcp.image_family` family (default `cesm-slurm-rocky9`);
  clusters boot from that family automatically. Build in another zone with
  `climorc gcp image build --zone <zone>`.
- AWS prints an **AMI id**. `climorc clusters add --cloud aws` (next step) writes the
  newest one into the entry as `image:`; a ParallelCluster's AMI cannot change in
  place, so moving to a newer one later is an explicit edit.
- To skip the observability agent in the image: `climorc gcp image build
  --no-observability`.

(Raw Packer equivalents are in the per-cloud READMEs under "Build the CESM Image".)

---

## 6. Deploy the clusters

A cluster is one entry in `clusters.yaml`, addressed by its **alias**. Its Terraform
root, gcluster blueprint and Ansible inventory are rendered from that entry at deploy
time; there is nothing to copy or hand-edit.

```bash
climorc clusters zones <region>                 # each zone: HPC compute offered, prod/dev room
climorc clusters add --zone <zone> --write      # alias e.g. usc1a
climorc clusters add --zone <zone> --dev --write   # its dev cluster (alias usc1a-dev)
climorc clusters add <alias> -z <zone> --write  # your own alias
climorc clusters render <alias>                 # optional: review the rendered root
climorc gcp cluster deploy <alias>              # Terraform -> gcluster -> Ansible (~10-15 min)
climorc aws cluster deploy <alias>              # Terraform (review the plan) -> Ansible over SSM
```

An HPC cluster lives in one zone, so `add` takes a zone; `clusters zones` shows what each
zone of a region offers. A zone holds one **prod** cluster, where jobs run, and one
**dev** cluster, where new images, partitions and cluster changes are tested before they
reach prod. `--dev` (or an alias ending in `-dev`) gets dev defaults (small node
ceilings, an isolated VPC). Names follow one rule on both clouds: alias
`<code><zone-letter>[-dev]`, cluster `cesm-<alias>`, bucket `<prefix>-model-data-<alias>`
(see "Prod and dev" and "Names" in [docs/CONFIGURATION.md](docs/CONFIGURATION.md); a
registry from before 0.4.0 moves over with `climorc clusters pin-names --write`). The cloud's first cluster becomes its default (`climorc clusters default
<alias>` changes it; `climorc clusters remove <alias>` drops an entry). An agent can do
all of this from "create a cluster in <region>": see the `create-cluster` skill in
`.claude/skills/` (it asks which zone).
An AWS entry must name its `partitions:` (instance types), as a GCP one names its machine
families; there is no default, and `clusters add` fills them from what the zone offers. Nothing on AWS needs `tfvars:` any more: the API role is
looked up, `image:` is filled in, secrets are derived, and a second cluster in the same
account reuses the first one's key pair and Session Manager setup. See
[docs/CONFIGURATION.md](docs/CONFIGURATION.md).

> **State backend: nothing to do.** Terraform backends can't interpolate
> variables, so each rendered root's `backend.tf` holds only the state key/prefix
> and the bucket is passed at init time. `climorc … cluster deploy` derives it
> from `CLIMORC_PREFIX` (`acme-tfstate`) and passes
> `-backend-config=bucket=…` automatically, and so does `climorc tf` for the
> roots that are not clusters (`bucket-sync`, the cost roots). See
> [docs/CONFIGURATION.md](docs/CONFIGURATION.md#terraform-backends).

> **AWS FSx note.** The first S3↔Lustre metadata import can time out on a
> populated bucket (`aws_fsx_data_repository_association` "timeout while waiting
> for state to become AVAILABLE"). It usually finishes minutes later: re-run
> `climorc aws cluster deploy <alias>` (Terraform is idempotent), or run only
> `climorc aws cluster configure <alias>` if just the Ansible step was skipped.
> Details in [docs/cluster-create.md](docs/cluster-create.md).

### Confirm each cluster is ready

Per [docs/cluster-create.md](docs/cluster-create.md), SSH in and check:

```bash
climorc gcp cesm ssh --cluster <alias>   # or: climorc aws cesm ssh --cluster <alias>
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
`output/runs/` into one central GCS bucket (`dest_bucket:` in bucket-sync.yaml). It's
created by `climorc tf apply bucket-sync`; `climorc bucket-sync` only
triggers/monitors the jobs it creates. Run it **after** the clusters exist,
since it reads their source buckets. Full doc: [bucket-sync/README.md](bucket-sync/README.md).

```bash
# bucket-sync.yaml: one job per cluster bucket (shape: bucket-sync.yaml.example)
# (`climorc clusters show <alias>` prints each bucket).
mkdir -p terraform/bucket-sync        # in your config root
cat > terraform/bucket-sync/terraform.tfvars <<'TFVARS'
prefix      = "acme"
project_id  = "acme-cesm"
aws_profile = "acme"
TFVARS
climorc tf plan bucket-sync
climorc tf apply bucket-sync          # needs BOTH clouds' creds (GCP ADC + AWS profile)
```

This provisions one transfer job per entry in `bucket-sync.yaml` (e.g.
`aws-<code><az-letter>-prod`, `gcp-<code><zone-letter>-dev`), an AWS read-only IAM
user + key in GCP Secret Manager, and the destination bindings. A cluster whose
bucket is the sink itself needs no job. List only the clusters you actually run.

Trigger and watch on demand:

```bash
climorc bucket-sync list
climorc bucket-sync run <job> -m      # trigger and monitor to completion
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
climorc gcp ws launch                 # Ubuntu VM, gcsfuse-mounts the default cluster's bucket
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

| # | File (gitignored) | Written by | Set |
|---|---|---|---|
| 1 | `.env` | `climorc init` | AWS profile, any admin knob |
| 2 | `clusters.yaml` | `climorc <cloud> init`, then `climorc clusters add` per cluster | nothing by hand |
| 3 | `bucket-sync.yaml` | `climorc bucket-sync init` and `job add` | nothing by hand |
| 4 | `terraform/bucket-sync/terraform.tfvars` | you (step 7) | prefix, project, profile |

Plus one-time, outside the repo: cloud auth, two state buckets, and the deploy
key stored in both secret managers. A new cluster is one more `clusters add`; its
Terraform root, blueprint and inventory are rendered, never copied.
