# climorc - GCP Cluster Toolkit

GCP implementation for running CESM (Community Earth System Model) workloads on GCP using Cluster Toolkit with HPC-optimized instances and Managed Lustre storage.

## Features

- **HPC-optimized cluster**: GCP Cluster Toolkit with three partitions — h4d (primary), h3 and c2d (fallbacks); machine types in [`climorc/machines.py`](../climorc/machines.py)
- **Auto-scaling**: Compute nodes scale from 0 to 50 (h4d) / 0 to 20 (h3, c2d) based on SLURM queue demand
- **High-performance storage**: Managed Lustre (9 TB, ~9 GB/s) for shared storage, GCS for archival
- **Keyless SSH**: IAP tunneling for secure, keyless SSH access
- **Task configuration helper**: Suggests NTASKS based on compset and resolution
- **Cloud-agnostic scripts**: Shared provisioning with AWS for consistency

## Prerequisites

### Google Cloud SDK and Tools

1. **Google Cloud SDK (gcloud)**:
   ```bash
   # Linux (Debian/Ubuntu)
   curl https://packages.cloud.google.com/apt/doc/apt-key.gpg | sudo gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg
   echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" | sudo tee -a /etc/apt/sources.list.d/google-cloud-sdk.list
   sudo apt-get update && sudo apt-get install google-cloud-cli

   # Or via snap
   sudo snap install google-cloud-cli --classic

   # Verify
   gcloud --version
   ```

2. **Cluster Toolkit (gcluster) — minimum v1.94.0**:
   ```bash
   # Download latest release
   wget https://github.com/GoogleCloudPlatform/cluster-toolkit/releases/latest/download/gcluster
   chmod +x gcluster
   sudo mv gcluster /usr/local/bin/

   # Verify (must be >= v1.94.0)
   gcluster --version
   ```

   See: https://cloud.google.com/hpc-toolkit/docs/setup/install-toolkit

   > **Why v1.94.0+?** The cluster image builds on the SchedMD **Rocky 9**
   > base, which is published only under **slurm-gcp 6.12**. v1.94.0 is the
   > first Toolkit release that both targets slurm-gcp 6.12 and relaxes the
   > Terraform core pin to `>= 1.12.2` (the 6.12 releases v1.86–v1.92
   > exact-pin Terraform `= 1.12.2`, which is incompatible here). Using an
   > older gcluster against these clusters risks a slurm-gcp control-plane
   > version mismatch. `deploy.sh` enforces this minimum. (issue #91)

3. **Terraform**:
   ```bash
   # Install via package manager or download
   wget https://releases.hashicorp.com/terraform/1.7.0/terraform_1.7.0_linux_amd64.zip
   unzip terraform_1.7.0_linux_amd64.zip
   sudo mv terraform /usr/local/bin/

   # Verify
   terraform --version
   ```

4. **Packer** (for image building):
   ```bash
   wget https://releases.hashicorp.com/packer/1.10.0/packer_1.10.0_linux_amd64.zip
   unzip packer_1.10.0_linux_amd64.zip
   sudo mv packer /usr/local/bin/

   # Verify
   packer --version
   ```

5. **Authenticate with GCP**:
   ```bash
   # Login to gcloud
   gcloud auth login

   # Set default project
   gcloud config set project YOUR_PROJECT_ID

   # Set up Application Default Credentials (for Terraform/Packer)
   gcloud auth application-default login
   ```

## GCP Project Setup

### Enable Required APIs

```bash
gcloud services enable \
  compute.googleapis.com \
  file.googleapis.com \
  storage.googleapis.com \
  secretmanager.googleapis.com \
  iam.googleapis.com \
  cloudresourcemanager.googleapis.com \
  serviceusage.googleapis.com \
  servicenetworking.googleapis.com \
  iap.googleapis.com
```

### Create the Terraform State Bucket

Create the GCS bucket for storing Terraform state (one-time setup):

```bash
gsutil mb -p "$CLIMORC_GCP_PROJECT" -l <region> gs://acme-tfstate
gsutil versioning set on gs://acme-tfstate
```

Both Terraform layers store state in this bucket:

| Layer | Managed by | State prefix |
|---|---|---|
| Deployment (network, data bucket, IAM, APIs) | `terraform` | `gcp/cesm-hpc/<deployment>` |
| Cluster (controller, Lustre, Slurm, ephemeral buckets) | `gcluster` | `gcp/cesm-hpc-gcluster/<deployment>` |

The cluster-layer remote backend is configured via `terraform_backend_defaults`
in each rendered blueprint (`blueprints/cesm-slurm.yaml` in the deployment root,
rendered from the `blueprints/{multi,h4d}.yaml` templates). It keeps
gcluster state durable and shared instead of local to `gcluster-out/`. Local
state is gitignored and per-machine: losing it makes `gcluster destroy` orphan
the ephemeral `*-startup-scripts-*` / slurm-files buckets, since their names
embed an unstable `random_id`. (issue #92)

#### Migrating an existing cluster's state to the remote backend

New and re-created deployments pick up the remote backend automatically. A
cluster that is **already running with local state** (its `gcluster-out/` was
generated before issue #92) needs a one-time, deliberate migration. Do it when
the cluster is **idle** (no in-flight `gcluster deploy`), and migrate in place
on the existing generated dir — do **not** regenerate a live deployment with
`./deploy.sh create`, which would risk the generated Terraform pointing at empty
remote state and recreating live resources.

```bash
# The rendered root; `climorc clusters render <alias>` prints its path.
cd ~/.cache/climorc/workspace/gcp/deployments/<alias>/gcluster-out/<deployment_name>/primary

# 0. Back up the local state (it is the only copy of live state).
cp terraform.tfstate /tmp/<deployment_name>.tfstate.bak

# 1. Add the GCS backend to the already-generated dir (prefix must match the
#    blueprint's terraform_backend_defaults). A fresh `gcluster create` would
#    generate this same block; here we add it without regenerating.
cat > terraform.backend.tf <<'EOF'
terraform {
  backend "gcs" {
    bucket = "acme-tfstate"
    prefix = "gcp/cesm-hpc-gcluster/<code>"   # <code><zone-letter>[-dev]
  }
}
EOF

# 2. Migrate local -> GCS (copies state, does NOT touch resources).
terraform init -backend-config=backend.hcl -migrate-state -force-copy

# 3. Confirm the migration is clean — this MUST print "No changes".
terraform plan
```

`init -migrate-state` copies the local `terraform.tfstate` to
`gs://acme-tfstate/gcp/cesm-hpc-gcluster/<code>` and leaves resources
untouched; the local file is then drained and can be deleted. If step 3 wants to
*create* infrastructure that already exists, stop — the backend prefix or state
copy is wrong; do not apply.

> A deployment with no local state needs no migration — its next deploy creates
> fresh state directly in the remote backend.

### Request Quota Increases

For HPC instances, you may need to request quota increases:

1. Go to **IAM & Admin > Quotas** in the Cloud Console
2. Filter for "H4D", "H3", and "C2D" in your cluster's region
3. Request increases for "H4D CPUs", "H3 CPUs", and "C2D CPUs", sized to max nodes x vCPUs per node (each family's machine type is in [`climorc/machines.py`](../climorc/machines.py))

## Deploy Key Setup (for CESM Mods)

The `apply-cesm-mods` command clones a private GitHub repository containing CESM source modifications. It authenticates using an SSH deploy key stored in GCP Secret Manager. You must set this up before running `apply-cesm-mods` on the cluster.

> Mods are **optional** — a cluster runs stock CESM without a mods repo, and
> without any deploy key. The repo layout `apply-cesm-mods` expects is documented
> in [docs/cesm-mods.md](../docs/cesm-mods.md).

### 1. Generate a Deploy Key

```bash
ssh-keygen -t ed25519 -f cesm-deploy-key -N "" -C "cesm-mods-deploy-key"
```

This creates two files: `cesm-deploy-key` (private) and `cesm-deploy-key.pub` (public).

### 2. Add the Public Key to GitHub

1. Go to your mods repository on GitHub (e.g., `github.com/acme/acme-cesm-mods`)
2. Navigate to **Settings > Deploy keys > Add deploy key**
3. Paste the contents of `cesm-deploy-key.pub`
4. Leave "Allow write access" unchecked (read-only is sufficient)
5. Click **Add key**

### 3. Store the Private Key in GCP Secret Manager

From the repository root:

```bash
climorc gcp deploy-key create --file cesm-deploy-key
```

This stores the private key as a secret named `cesm-github-deploy-key` in GCP Secret Manager (in your GCP project, `$CLIMORC_GCP_PROJECT`). The command is idempotent — it creates the secret on first run and adds a new version on subsequent runs.

The cluster's service account must have the `roles/secretmanager.secretAccessor` role to read the secret at runtime. This is already configured in the Terraform infrastructure.

### 4. Clean Up the Local Key

```bash
rm cesm-deploy-key cesm-deploy-key.pub
```

The key now lives only in Secret Manager and GitHub. Do not commit it to the repository.

### Using a Custom Mods Repository

By default, `apply-cesm-mods` clones `$CESM_MODS_GH_ORG/cesm-mods.git` (with `CESM_MODS_GH_ORG` defaulting to the `myorg` placeholder) and reads the secret named `cesm-github-deploy-key`. Declare the defaults in the `cesm_mods:` block of `clusters.yaml` (top level for every cluster; a cluster entry may carry its own `cesm_mods:` merged over it), then run `climorc gcp cluster configure <cluster>`:

```yaml
cesm_mods:
  repo: git@github.com:myorg/my-cesm-mods.git
  secret: myorg-cesm-mods-deploy-key       # deploy key for the default repo
  ref: main                                # default -b (optional)
  aliases:                                 # short names: apply-cesm-mods -r extra
    extra: {url: git@github.com:myorg/extra-mods.git, secret: extra-mods-deploy-key}
```

(The old `CLIMORC_CESM_MODS_*` `.env` vars are deprecated; see [docs/cesm-mods.md](../docs/cesm-mods.md).) A repo with its own deploy key needs its `secret` in the alias; the default repo's secret is used for the default repo only. Users can still override per shell or per run:

```bash
apply-cesm-mods -r git@github.com:myorg/other-mods.git -s other-mods-deploy-key
CESM_MODS_SECRET=other-mods-deploy-key apply-cesm-mods -r git@github.com:myorg/other-mods.git
```

Store each key under the secret name you configured (the cluster service account can read any secret in the project):

```bash
climorc gcp deploy-key create --file path/to/key --name myorg-cesm-mods-deploy-key
```

Precedence, the alias format and `-r` validation are documented in [docs/cesm-mods.md](../docs/cesm-mods.md).

Run `apply-cesm-mods --help` on the cluster for the full list of options and environment variables.

### Running pure (unmodded) CESM

CAM is a shared source tree, so mods that `apply-cesm-mods` overlays onto it persist across builds. To go back to unmodified CESM, restore stock CAM before building:

```bash
restore-cam
./case.build
```

`restore-cam` is the CAM-restore step of `apply-cesm-mods` on its own — no repo clone, no overlays — restoring the shared CAM tree from the stock snapshot. It does not need to run from a case directory. Run `restore-cam --help` for details.

### Running CESM 2.2.0 (side-by-side with 2.1.5)

The cluster ships **two CESM versions installed side-by-side** (issue #159):

| Version | Tree | Machine (`--mach`) | Default |
|---|---|---|---|
| 2.1.5 | `/shared/cesm/CESM2.1.5/` | `gcp-cluster-toolkit` | yes |
| 2.2.0 | `/shared/cesm/CESM2.2.0/` | `gcp-cluster-toolkit-cesm22` | no |

2.1.5 remains the default and is unchanged. 2.2.0 (CAM6.3, spectral-element / CSLAM / variable-resolution grids for higher resolutions) is installed by Ansible and is fully additive — use it explicitly by pointing at the 2.2.0 `create_newcase` and its machine. Set `CESM_VERSION=2.2.0` before sourcing `set_case_env.sh` (and before `sync-cesm-data`) so the build/output/sync all target the 2.2.0 tree:

```bash
cd /shared/cesm/CESM2.2.0/CESM2.2.0/cime/scripts
./create_newcase --case /shared/cesm/cases/my_ne30_case \
  --compset F2000climo --res ne30pg3_ne30pg3_mg17 \
  --mach gcp-cluster-toolkit-cesm22 --run-unsupported

cd /shared/cesm/cases/my_ne30_case
export CESM_VERSION=2.2.0            # scopes EXEROOT/output/sync to the 2.2.0 tree
source /shared/cesm/scripts/set_case_env.sh
./case.setup
./case.build
./case.submit
```

Notes:

- **Input data auto-downloads.** CIME's `check_input_data` fetches whatever the
  compset+resolution needs from NCAR at `case.submit` (the NCAR SVN cert-trust is
  pre-seeded). `sync-input` / the bucket cache is a speed optimization, not a
  requirement — high-res cases self-provision.
- **`--mach` selects the version.** The `-cesm22` machine scopes
  `CIME_OUTPUT_ROOT` / `DOUT_S_ROOT` to `/shared/cesm/CESM2.2.0/`, so 2.2.0 and
  2.1.5 runs never collide.
- **Mods are 2.1.5-only for now.** `apply-cesm-mods` targets the 2.1.5 CAM tree;
  do not run it against 2.2.0 yet (CAM6.3 mods port is future work).

## Installation

```bash
# Clone the repository
git clone https://github.com/stardust-initiative/climorc.git
cd climorc

# Install dependencies
uv sync  # or pip install -e . for global installation
```

## Quick Start Guide

### 1. Build the CESM Image

First, build the custom CESM Slurm image:

```bash
cd gcp/bakery/cesm-hpc
packer init cesm-slurm.pkr.hcl
packer build -var 'project_id=YOUR_PROJECT' cesm-slurm.pkr.hcl
```

Or use the climorc CLI:

```bash
climorc gcp image build
```

**Build, test, promote.** A build lands in `cesm-slurm-rocky9-test`, which dev
clusters boot. Prod clusters boot `cesm-slurm-rocky9`, and their instance templates
follow the family: every node they create boots its newest image. So an image
reaches prod only once a dev cluster has run it:

```bash
climorc gcp image build                  # -> cesm-slurm-rocky9-test
climorc gcp cluster deploy <alias>-dev   # then run docs/gcp-e2e-test.md on it
climorc gcp image promote                # newest tested image -> cesm-slurm-rocky9 (asks first)
```

**Nodes never update their own packages.** The image masks Rocky's `dnf-makecache`
and `dnf-automatic` timers, so the controller and every compute node run exactly the
packages the image was built with, and nothing changes under a running job. The
price is that **security fixes reach a cluster only through a new image**: build,
test and promote it as above. Compute nodes a prod cluster creates after the promote
boot it; the controller keeps the image it was deployed from until the cluster is
redeployed. AWS behaves the same way: ParallelCluster turns off Ubuntu's unattended
upgrades on its AMIs, and a cluster keeps its AMI for life.

### 2. Register the Cluster and Deploy Base Infrastructure

Clusters are entries in `clusters.yaml`; climorc renders each one's Terraform root
into its workspace. Create the config root, add an entry from what the zone offers,
then plan (and apply) the VPC, IAM, storage, and other base resources:

```bash
climorc init --prefix <prefix> --gcp-project <project>
climorc clusters add <alias> -z <zone> --write
climorc clusters render <alias>               # review the rendered root
climorc gcp cluster base <alias> --apply      # base infrastructure only
```

### 3. Deploy the Slurm Cluster

Generate the cluster config from the blueprint and deploy it:

```bash
climorc gcp cluster create <alias>    # Generate cluster config
climorc gcp cluster deploy <alias>    # Deploy the cluster (~10-15 minutes) + Ansible
```

### 4. Connect to the Cluster

```bash
# SSH to controller via IAP tunnel
climorc gcp cesm ssh

# Check cluster status
climorc gcp cesm status
```

### 5. Run CESM

Once connected to the cluster:

```bash
# Sync input data from GCS
sync-input

# Create a new case
cd /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts
./create_newcase --case /shared/cesm/cases/my_test \
  --compset F2000climo --res f19_f19_mg17 \
  --mach gcp-cluster-toolkit --run-unsupported

# Setup the case
cd /shared/cesm/cases/my_test
apply-cesm-mods                              # Apply source modifications
source /shared/cesm/scripts/set_case_env.sh  # Set environment

# Configure and build
./case.setup
./case.build

# Configure runtime (get recommendations first)
climorc gcp cesm suggest-tasks F2000climo f19_g17 --nodes 2
./xmlchange STOP_OPTION=ndays,STOP_N=5

# Submit the job
./case.submit
```

### 6. Sync Results to GCS

After the run completes:

```bash
sync-cesm-data -c my_test -d "Test run with F2000climo"
```

### 7. Destroy the Cluster

When done:

```bash
# Destroy the Slurm cluster (runs the teardown guardrails)
climorc gcp cluster destroy <alias>
```

Base infrastructure (VPC, IAM, data bucket) is kept; data buckets carry `prevent_destroy`.

## CLI Command Reference

### Cluster Management

| Command | Description |
|---------|-------------|
| `climorc gcp cesm ssh` | SSH to cluster controller via IAP |
| `climorc gcp cesm status` | Show cluster status and jobs |

Cluster lifecycle (create, deploy, destroy) is managed via `climorc gcp cluster create|deploy|destroy` or the lower-level `deploy.sh` script. See the [Quick Start](#quick-start-guide) for details.

### Task Configuration

| Command | Description |
|---------|-------------|
| `climorc gcp cesm suggest-tasks COMPSET RES` | Get NTASKS recommendations |
| `climorc gcp cesm suggest-tasks B1850 f19_g17 --nodes 4` | Specify node count |

### Image Management

| Command | Description |
|---------|-------------|
| `climorc gcp cesm images list` | List available CESM cluster images |

Cluster image building is done via Packer directly or `climorc gcp image build`. See [Build the CESM Image](#1-build-the-cesm-image).

### Workstation Commands

| Command | Description |
|---------|-------------|
| `climorc gcp ws launch [NAME]` | Create workstation |
| `climorc gcp ws list` | List all workstations |
| `climorc gcp ws ssh [NAME]` | SSH to workstation |
| `climorc gcp ws ssh --controller` | SSH to cluster controller via IAP |
| `climorc gcp ws start [NAME]` | Start stopped workstation |
| `climorc gcp ws stop [NAME]` | Stop workstation (preserves data) |
| `climorc gcp ws destroy [NAME]` | Delete workstation |
| `climorc gcp ws code [NAME]` | Open VS Code remote |
| `climorc gcp ws code --controller` | VS Code to cluster controller via IAP |
| `climorc gcp ws upload FILE` | Upload file to workstation |
| `climorc gcp ws upload FILE --controller` | Upload file to cluster controller |
| `climorc gcp ws download PATH` | Download file from workstation |
| `climorc gcp ws download PATH --controller` | Download file from cluster controller |

### Workstation Credentials (Service Account, Not Interactive Login)

A workstation launches as the dedicated least-privilege service account created
by the Terraform `iam` module (`cesm-analysis-ws-<code><zone-letter>`), derived at runtime as
`{ws_service_account_id}@{project_id}.iam.gserviceaccount.com`. climorc picks the
SA by the launch zone's **region** (a per-region deployment resource, so any zone
in the region maps to it); override the region→SA map with the JSON env var
`CLIMORC_GCP_WS_SERVICE_ACCOUNTS`.

The SA is granted four roles, so climorc on the workstation reaches the controller
over IAP using the instance's own identity — **no `gcloud auth login` and no
copied credentials**:

- `roles/iap.tunnelResourceAccessor` — open the IAP tunnel to the controller
- `roles/compute.osLogin` — SSH in via OS Login
- `roles/compute.viewer` — resolve the controller instance
- `roles/iam.serviceAccountUser` **on the controller's service account** — the
  controller runs as a service account, and OS Login into a VM that runs as a
  service account requires the caller to be able to "act as" that SA. Without this
  the tunnel opens and OS Login authenticates, but the controller's `sshd` still
  rejects the key with `Permission denied (publickey)`. The other three roles are
  necessary but **not sufficient** — this fourth grant is what makes SSH succeed.
  (Controllers currently run as the project's *default compute* SA, so the grant
  targets that SA; see the `iam` module's `workstation_act_as_controller_sa`.)

On a headless workstation (e.g. driven by a Claude agent), `climorc` never blocks
on an interactive login prompt; it fails fast with guidance if the SA is missing a
role.

**Migrating an existing workstation** to the dedicated SA (no recreation — disk and
config are preserved). The service account can only be changed while the instance
is stopped:

```bash
gcloud compute instances stop <WORKSTATION> --zone <ZONE> --project <PROJECT>
gcloud compute instances set-service-account <WORKSTATION> --zone <ZONE> --project <PROJECT> \
  --service-account cesm-analysis-ws-<region>@<PROJECT>.iam.gserviceaccount.com \
  --scopes cloud-platform
gcloud compute instances start <WORKSTATION> --zone <ZONE> --project <PROJECT>   # if it was running
```

## Directory Structure on Cluster

```
/shared/cesm/
├── CESM2.1.5/
│   └── CESM2.1.5/          # CESM source (nested)
│       └── cime/scripts/
├── cases/                   # Case directories
├── inputdata/               # Input data (synced from GCS)
├── scripts/                 # Helper scripts
│   └── set_case_env.sh
└── tmp/                     # Temporary files

/opt/cesm/
├── hdf5/                    # HDF5 libraries
├── netcdf/                  # NetCDF libraries
├── pnetcdf/                 # Parallel NetCDF
└── setup/
    └── init_cesm.sh         # First-time setup script
```

## GCS Data Locations

| GCS Path | Purpose |
|----------|---------|
| `gs://{prefix}-model-data-<code>/input/` | CESM input datasets |
| `gs://{prefix}-model-data-<code>/output/runs/` | Archived model output |
| `gs://{prefix}-model-scratch-<code>/` | Temporary staging (30-day lifecycle) |

## Configuration Variables

### Terraform Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `project_id` | (required) | GCP project ID |
| `region` | derived from `zone` | GCP region |
| `zone` | from the `clusters.yaml` entry | GCP zone |
| `cluster_name` | `cesm-cluster` | Cluster name |
| `h4d_max_nodes` | `50` | Max h4d compute nodes |
| `h3_max_nodes` | `20` | Max h3 compute nodes (fallback) |
| `c2d_max_nodes` | `20` | Max c2d compute nodes (fallback) |
| `h4d_machine_type` | `climorc/machines.py` | Primary HPC node type |
| `h3_machine_type` | `climorc/machines.py` | Fallback HPC node type |
| `c2d_machine_type` | `climorc/machines.py` | Wide-availability fallback |

### Environment Variables

| Variable | Description |
|----------|-------------|
| `PROJECT_ID` | GCP project ID (for deploy.sh) |
| `REGION` | GCP region |
| `ZONE` | GCP zone |
| `DEPLOYMENT_NAME` | Cluster name |

## Troubleshooting

### "Controller not found"

The cluster may not be fully deployed yet. Check status:

```bash
climorc gcp cesm status
gcloud compute instances list --filter="labels.slurm_cluster_name=cesm-cluster"
```

### "Permission denied" errors

Ensure your account has the required IAM roles:

```bash
# Check current roles
gcloud projects get-iam-policy YOUR_PROJECT --format="table(bindings.role)"

# Required roles:
# - roles/compute.instanceAdmin.v1
# - roles/iam.serviceAccountUser
# - roles/storage.objectAdmin
```

### Compute nodes not scaling

Check Slurm controller logs:

```bash
# SSH to controller
climorc gcp cesm ssh

# Check controller logs
sudo journalctl -u slurmctld -f
```

### Nodes flagged "not responding" and jobs requeued

Symptom: `slurmctld.log` shows `Node <name> not responding` for a node that came up fine and
was running a job, and the job is requeued. Look for the timing signature — the flag lands
**exactly 300 s after a slurmctld restart**, on a node that registered in the seconds *after*
that restart:

```bash
climorc gcp cesm ssh --cluster <alias>
sudo grep -E 'Running as primary|now responding|not responding' /var/log/slurm/slurmctld.log | tail -40
```

This is #208 (pre-release tracker): Cluster Toolkit PR
#4609 put an unconditional `systemctl restart slurmctld` on the autoscale hot path, so the
controller restarts on every node power-up. It is **not** fixable by tuning timeouts — the
flag is immune to `SlurmdTimeout`, `ResumeTimeout`, `SuspendTimeout` and `BatchStartTimeout`
alike. We carry a patch for it; confirm it is live on the controller:

```bash
grep -q 'restart=False' /slurm/scripts/slurmsync.py && echo "OK: topology patch live"
```

If that fails, the cluster is running unpatched Google code — re-run
`climorc gcp cluster deploy <alias>` and reboot the controller. Do not hand-edit
`/slurm/scripts`: it is overwritten from the cluster's GCS bucket on every boot. See
**Vendored slurm-gcp Patches** in [AGENTS.md](../AGENTS.md).

A *different* symptom, `not resumed by ResumeTimeout`, means the node genuinely took longer
to provision than the partition's `ResumeTimeout` (h4d measures 563-576 s). That one is a
blueprint setting, and it must be set **on the partition** — a partition-level
`ResumeTimeout` shadows the global one from `cloud_parameters.resume_timeout`.

### Build fails with library errors

Ensure environment is set:

```bash
source /shared/cesm/scripts/set_case_env.sh
```

### IAP tunnel connection issues

Ensure IAP API is enabled and firewall rules allow IAP:

```bash
gcloud services enable iap.googleapis.com

# Check firewall rules
gcloud compute firewall-rules list --filter="name~iap"
```

## Cost Optimization

- **Auto-scaling**: Compute nodes scale to 0 when idle
- **Spot/Preemptible**: Consider using spot instances for non-critical workloads
- **Storage lifecycle**: Scratch bucket auto-deletes files after 30 days
- **Right-sizing**: Use `suggest-tasks` to avoid over-provisioning

## Architecture Comparison

| Component | AWS | GCP |
|-----------|-----|-----|
| Cluster Orchestration | ParallelCluster | Cluster Toolkit |
| Job Scheduler | Slurm | Slurm (SchedMD) |
| HPC Instances | hpc7a / hpc6a | h4d / h3 / c2d |
| High-Speed Network | EFA | Cloud RDMA |
| Parallel Filesystem | FSx for Lustre | Managed Lustre (DDN EXAScaler) |
| Object Storage | S3 | GCS |
| Secure Access | SSM | IAP |

## License

Apache License 2.0 - See LICENSE file for details.

For explicit identity, image reuse and same-region zone changes, see the
[setup and reuse recipe](../docs/isolated-gcp-recipe.md).
