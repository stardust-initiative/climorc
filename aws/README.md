# climorc - AWS ParallelCluster

AWS implementation for running CESM (Community Earth System Model) workloads on AWS ParallelCluster with HPC-optimized instances and FSx for Lustre storage.

## Features

- **HPC-optimized cluster**: AWS ParallelCluster with three queues — production (default; runs the instance type the cluster's `compute:` names), hpc7a-48xl (hpc7a.48xlarge), and hpc6a-48xl (hpc6a.48xlarge), all EFA-enabled; queues and core counts are defined in [`climorc/machines.py`](../climorc/machines.py)
- **Auto-scaling**: Compute nodes scale from 0 to 50 based on SLURM queue demand
- **High-performance storage**: FSx for Lustre with automatic S3 synchronization
- **Keyless SSH**: SSM Session Manager for secure, keyless SSH access (default)
- **Workstation management**: Separate workstation machines with S3 access for post-processing
- **VS Code integration**: One-command remote development setup
- **Task configuration helper**: Suggests NTASKS based on compset and resolution

## Prerequisites

### AWS CLI and Tools

1. **AWS CLI v2**:
   ```bash
   # Linux
   curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"
   unzip awscliv2.zip
   sudo ./aws/install

   # Verify
   aws --version
   ```

2. **AWS SSM Session Manager Plugin** (for keyless SSH):
   ```bash
   # Ubuntu/Debian
   curl "https://s3.amazonaws.com/session-manager-downloads/plugin/latest/ubuntu_64bit/session-manager-plugin.deb" -o "session-manager-plugin.deb"
   sudo dpkg -i session-manager-plugin.deb

   # Verify
   session-manager-plugin --version
   ```

3. **AWS ParallelCluster CLI** (for cluster management):
   ```bash
   pip install aws-parallelcluster

   # Verify
   pcluster version
   ```

4. **Authenticate with AWS**:
   ```bash
   # Recommended: token-based SSO login (no long-lived keys).
   # One-time setup, then re-run `climorc aws login` whenever the session expires.
   aws configure sso --profile acme   # one-time
   climorc aws login --profile acme   # == `aws sso login --profile acme`

   # Alternative: static access keys
   aws configure --profile acme
   ```
   climorc uses the AWS **default credential chain** — set `CLIMORC_AWS_DEFAULT_PROFILE`
   (or `AWS_PROFILE`) to select a profile, or leave it unset on a workstation to use
   the attached IAM role. Any auth method the `aws` CLI understands works; climorc does
   not manage credentials itself.

5. **Create the Terraform state bucket** (one-time setup):
   ```bash
   aws s3api create-bucket --bucket acme-tfstate \
     --region <region> --create-bucket-configuration LocationConstraint=<region> \
     --profile acme
   aws s3api put-bucket-versioning --bucket acme-tfstate \
     --versioning-configuration Status=Enabled --profile acme
   aws s3api put-bucket-encryption --bucket acme-tfstate \
     --server-side-encryption-configuration \
     '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}' \
     --profile acme
   aws s3api put-public-access-block --bucket acme-tfstate \
     --public-access-block-configuration \
     BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true \
     --profile acme
   ```

### VS Code (for workstation access)

**Note**: VS Code Remote-SSH requires SSH key-based authentication. The keyless SSM-only mode is for terminal access only.

1. Download from [code.visualstudio.com](https://code.visualstudio.com/)
2. Install the [Remote - SSH extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-ssh)
3. Verify the `code` command is available in your shell
4. (Optional) Set up SSH keys if you want to use `climorc aws ws code` command

## Deploy Key Setup (for CESM Mods)

The `apply-cesm-mods` command clones a private GitHub repository containing CESM source modifications. It authenticates using an SSH deploy key stored in AWS Secrets Manager. You must set this up before running `apply-cesm-mods` on the cluster.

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

### 3. Store the Private Key in AWS Secrets Manager

From the repository root:

```bash
climorc aws deploy-key create --file cesm-deploy-key
```

This stores the private key as a secret named `cesm-github-deploy-key` in AWS Secrets Manager (in the default cluster's region, with the selected profile). The command is idempotent — it creates the secret on first run and updates the value on subsequent runs.

### 4. Clean Up the Local Key

```bash
rm cesm-deploy-key cesm-deploy-key.pub
```

The key now lives only in Secrets Manager and GitHub. Do not commit it to the repository.

### Using a Custom Mods Repository

By default, `apply-cesm-mods` clones `$CESM_MODS_GH_ORG/cesm-mods.git` (with `CESM_MODS_GH_ORG` defaulting to the `myorg` placeholder) and reads the secret named `cesm-github-deploy-key`. Declare the defaults in the `cesm_mods:` block of `clusters.yaml` (top level for every cluster; a cluster entry may carry its own `cesm_mods:` merged over it), then run `climorc aws cluster configure <cluster>`:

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

Store each key under the secret name you configured, and add that name to the cluster's `secret_names` in `clusters.yaml` — the head node can read only the secrets listed there:

```bash
climorc aws deploy-key create --file path/to/key --name myorg-cesm-mods-deploy-key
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

The head node ships **two CESM versions installed side-by-side** (issue #159):

| Version | Tree | Machine (`--mach`) | Default |
|---|---|---|---|
| 2.1.5 | `/shared/cesm/CESM2.1.5/` | `aws-pcluster` | yes |
| 2.2.0 | `/shared/cesm/CESM2.2.0/` | `aws-pcluster-cesm22` | no |

2.1.5 remains the default and is unchanged. 2.2.0 (CAM6.3, spectral-element / CSLAM / variable-resolution grids for higher resolutions) is installed by Ansible and is fully additive — use it explicitly by pointing at the 2.2.0 `create_newcase` and its machine. Set `CESM_VERSION=2.2.0` before sourcing `set_case_env.sh` (and before `sync-cesm-data`) so the build/output/sync all target the 2.2.0 tree:

```bash
cd /shared/cesm/CESM2.2.0/CESM2.2.0/cime/scripts
./create_newcase --case /shared/cesm/cases/my_ne30_case \
  --compset F2000climo --res ne30pg3_ne30pg3_mg17 \
  --mach aws-pcluster-cesm22 --run-unsupported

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
- **AWS side-by-side is not yet live-tested** — the configs mirror the
  GCP-validated ones; validate with a test case before production use.

## Installation

```bash
# Clone the repository
git clone https://github.com/stardust-initiative/climorc.git
cd climorc

# Install dependencies
uv sync  # or pip install -e . for global installation
```

## Quick Start Guide

### Basic Workflow

1. **Connect to the cluster head node**:
   ```bash
   # SSM direct session (keyless, default)
   climorc aws cesm ssh
   # Once connected, run: sudo su - ubuntu
   # Then: cd /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts

   # SSH with default key (~/.ssh/acme-cesm-parallelcluster)
   climorc aws cesm ssh -k

   # SSH with custom key path
   climorc aws cesm ssh --key-path ~/.ssh/other-key.pem
   ```

2. **Check cluster status**:
   ```bash
   climorc aws cesm status
   ```

3. **Get NTASKS recommendations for your run**:
   ```bash
   climorc aws cesm suggest-tasks B1850 f19_g17
   ```

4. **Create and run a CESM case** (on the head node):

   The complete workflow is designed to run from the case directory. Here's a full example:

   ```bash
   # Define your case parameters
   MODEL=X                              # Compset (X=dead components for testing, F2000climo, B1850, etc.)
   RES=f19_f19_mg17                      # Resolution
   CASE_NAME=test_${MODEL}_${RES}        # Case name (will be created in /shared/cesm/cases/)

   # ---------------------------------------------------------------------
   # Step 1: Create the case
   # ---------------------------------------------------------------------
   # Navigate to CIME scripts directory
   cd /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts

   # Create the case - this sets up the case directory structure
   ./create_newcase \
       --case /shared/cesm/cases/$CASE_NAME \
       --compset $MODEL \
       --res $RES \
       --mach aws-pcluster \
       --run-unsupported

   # ---------------------------------------------------------------------
   # Step 2: Move to case directory (all remaining work happens here)
   # ---------------------------------------------------------------------
   cd /shared/cesm/cases/$CASE_NAME

   # ---------------------------------------------------------------------
   # Step 3: Sync input data from S3 (if not already cached)
   # ---------------------------------------------------------------------
   # This downloads required input datasets from S3 to /shared/cesm/inputdata
   # Only downloads files that aren't already present (incremental sync)
   sync-input

   # ---------------------------------------------------------------------
   # Step 4: Apply CESM source modifications
   # ---------------------------------------------------------------------
   # Clones the mods repo to ./.cesm-mods/ and overlays:
   #   - src/case/*  onto the case dir  (SourceMods/, user_nl_*; additive)
   #   - src/cam/*   onto CAM           (only files that already exist there)
   # Full contract: docs/cesm-mods.md
   apply-cesm-mods

   # To update mods later (pull latest changes):
   # apply-cesm-mods -p

   # To use a different branch:
   # apply-cesm-mods -b feature-branch

   # ---------------------------------------------------------------------
   # Step 5: Set up the environment
   # ---------------------------------------------------------------------
   # This configures library paths (NetCDF, HDF5, MPI) based on the case's
   # mpilib setting, and sets EXEROOT to the shared build directory
   source /shared/cesm/scripts/set_case_env.sh

   # ---------------------------------------------------------------------
   # Step 6: Configure the run parameters
   # ---------------------------------------------------------------------
   # Adjust these based on your run requirements:
   ./xmlchange STOP_OPTION=nsteps    # Stop after N steps (nsteps, ndays, nmonths, nyears)
   ./xmlchange STOP_N=10             # Number of steps/days/months/years
   ./xmlchange REST_OPTION=never     # Restart file frequency (never for short test runs)

   # Task configuration (use 'climorc aws cesm suggest-tasks' for recommendations)
   ./xmlchange NTASKS=32             # Total MPI tasks
   ./xmlchange NTHRDS=1              # OpenMP threads per task
   ./xmlchange MAX_TASKS_PER_NODE=192 # Match the compute type's cores (climorc/machines.py)

   # ---------------------------------------------------------------------
   # Step 7: Setup and build the case
   # ---------------------------------------------------------------------
   ./case.setup      # Generate run scripts and namelists
   ./case.build      # Compile the model (takes ~2-5 minutes)

   # ---------------------------------------------------------------------
   # Step 8: Submit the job to SLURM
   # ---------------------------------------------------------------------
   ./case.submit     # Submits to the SLURM queue

   # ---------------------------------------------------------------------
   # Step 9: Monitor the job
   # ---------------------------------------------------------------------
   squeue            # View job queue (while the job is running)
   sacct -j <job_id> # Job accounting after completion (clusters with Slurm accounting)

   # `sacct` needs Slurm accounting (`enable_slurm_accounting`); without it you get
   # "Slurm accounting storage is disabled". Either way, the
   # case's CaseStatus file and run logs are the record of what CESM did:
   grep -E 'success|error' /shared/cesm/cases/$CASE_NAME/CaseStatus
   ```

5. **After the run completes - sync output to S3**:

   ```bash
   # From the case directory, sync all output to S3
   # This uploads: output files, archive, logs, and case configuration
   sync-cesm-data -d "Description of this run"

   # Or explicitly specify the case name (useful when running from outside the case directory):
   sync-cesm-data -c $CASE_NAME -d "Description of this run"

   # The data is uploaded to:
   # s3://acme-cesm-data/output/runs/<timestamp>-<jobid>-cesm-<description>/
   ```

   **Note**: When run from a CESM case directory, the case name is auto-detected. The script verifies you're in a valid case directory by checking for essential files (`env_case.xml`, `env_run.xml`, `case.setup`, `case.build`, `case.submit`).

6. **Monitor running jobs**:
   ```bash
   squeue                    # View job queue
   tail -f /shared/cesm/logs/cesm-run-<job_id>.out  # Live output
   sacct -j <job_id>         # After completion (clusters with Slurm accounting)
   ```

### Working with Workstations

Analysis workstations are separate EC2 instances for post-processing model output without using cluster resources.

```bash
# Launch your personal workstation (creates USERNAME-ws)
climorc aws ws launch

# SSH into workstation (uses SSM by default)
climorc aws ws ssh

# Open VS Code connected to workstation
climorc aws ws code

# Upload data to workstation
climorc aws ws upload ./local-file.nc

# Download results from workstation
climorc aws ws download /home/ubuntu/results.nc

# Stop workstation (preserves data, stops billing)
climorc aws ws stop

# Start workstation again
climorc aws ws start

# Change instance type when starting
climorc aws ws start --instance-type r5.4xlarge

# Destroy workstation (permanently deletes)
climorc aws ws destroy
```

### Accessing the Head Node from Workstation Commands

```bash
# SSH to head node instead of workstation
climorc aws ws ssh --headnode

# Open VS Code on head node
climorc aws ws code --headnode

# Upload to head node
climorc aws ws upload ./file.txt --headnode

# Download from head node
climorc aws ws download /path/to/file --headnode
```

### Workstation Credentials (Instance Role, Not Copied Keys)

A workstation authenticates to AWS via its attached IAM instance role
(`ParallelClusterS3Access`), so **no AWS credentials are ever copied onto it**.
The launch user-data sets `CLIMORC_AWS_DEFAULT_PROFILE=` (empty), which tells
climorc to use the default credential chain — the instance role — instead of a
named profile. That role can resolve the head node by EC2 tag and open an SSM
session to it, so a Claude agent on the workstation can submit, monitor, and sync
CESM jobs with no key management. Off a workstation (e.g. your laptop), climorc
still resolves credentials from `--profile` / `CLIMORC_AWS_DEFAULT_PROFILE` as
before — and, when neither is set, from the default AWS credential chain.

**Migrating an existing workstation** (one launched before this was baked into the
user-data): the IAM policy applies to the role live, so only two on-box bits are
needed — the SSM plugin and the empty-profile env. No recreation:

```bash
# on the workstation (or via `aws ssm send-command`):
curl -fsSL "https://s3.amazonaws.com/session-manager-downloads/plugin/latest/ubuntu_64bit/session-manager-plugin.deb" -o /tmp/smp.deb
sudo DEBIAN_FRONTEND=noninteractive dpkg -i /tmp/smp.deb && rm -f /tmp/smp.deb
echo 'export CLIMORC_AWS_DEFAULT_PROFILE=' | sudo tee /etc/profile.d/climorc.sh
sudo chmod 644 /etc/profile.d/climorc.sh   # then re-login
```

> Note: set the profile to *empty*, not unset-to-a-named-profile — an empty
> `CLIMORC_AWS_DEFAULT_PROFILE` makes climorc clear `AWS_PROFILE` entirely and fall
> through to the instance role. (Exporting `AWS_PROFILE=` directly, by contrast,
> makes the AWS CLI look for a profile literally named `""` and fail.)

## Command Structure

```
climorc aws
├── cesm                          # CESM/Cluster management
│   ├── ssh                       # SSH into head node
│   ├── status                    # Show cluster and job status
│   ├── suggest-tasks             # Get NTASKS recommendations
│   └── images                    # Image management
│       └── list                  # List available AMIs
└── ws                            # Workstation management
    ├── launch                    # Create/start workstation
    ├── list                      # List all workstations
    ├── start                     # Start stopped workstation
    ├── stop                      # Stop workstation
    ├── destroy                   # Delete workstation
    ├── ssh                       # SSH into workstation
    ├── code                      # Open VS Code
    ├── upload                    # Upload files
    ├── download                  # Download files
    └── setup-claude              # Copy Claude credentials to workstation
```

## Command Reference

### Cluster Commands

#### `climorc aws cesm ssh`
Connect to the ParallelCluster head node.

```bash
climorc aws cesm ssh                      # SSM direct session (default, no SSH key required)
climorc aws cesm ssh -k                   # SSH with default key (~/.ssh/acme-cesm-parallelcluster)
climorc aws cesm ssh --key-path ~/.ssh/x  # SSH with custom key
```

**Options:**
- `--key, -k`: Use SSH with the default key (`~/.ssh/acme-cesm-parallelcluster`)
- `--key-path`: Use SSH with a custom key path (implies `--key`)

**Note**: The default SSM direct session starts a shell session using AWS credentials only. Once connected:
- Run `sudo su - ubuntu` to switch to the ubuntu user
- Run `cd /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts` to navigate to CESM scripts

#### `climorc aws cesm status`
Show cluster status and running SLURM jobs.

```bash
climorc aws cesm status
```

#### `climorc aws cesm suggest-tasks`
Get NTASKS configuration recommendations for a CESM run.

```bash
climorc aws cesm suggest-tasks B1850 f19_g17           # Coupled run
climorc aws cesm suggest-tasks FHIST f09_g17 --nodes 4 # Override nodes
climorc aws cesm suggest-tasks I2000Clm50Sp f19_g17    # Land-only
```

**Options:**
- `--nodes, -n`: Override recommended number of nodes
- `--tasks-per-node`: Tasks per node (default: the cores of the cluster's `compute:` type, from `climorc/machines.py`)
- `--no-xmlchange`: Hide xmlchange command output

### Workstation Commands

#### `climorc aws ws launch`
Launch or start your personal workstation.

```bash
climorc aws ws launch                              # Default: USERNAME-ws
climorc aws ws launch my-workstation               # Custom name
climorc aws ws launch --instance-type r5.2xlarge   # Custom instance type
```

#### `climorc aws ws ssh`
Connect to a workstation or head node.

```bash
climorc aws ws ssh                     # Default workstation (USERNAME-ws) via SSM
climorc aws ws ssh my-workstation      # Specific workstation via SSM
climorc aws ws ssh --headnode          # Head node via SSM
climorc aws ws ssh -k                  # SSH with default key
climorc aws ws ssh --key-path ~/.ssh/x # SSH with custom key
```

**Options:**
- `--key, -k`: Use SSH with the default key (`~/.ssh/acme-cesm-parallelcluster`)
- `--key-path`: Use SSH with a custom key path (implies `--key`)
- `--headnode`: Connect to head node instead of workstation

**Note**: The default SSM direct session requires only AWS credentials (no SSH key). Once connected, run `sudo su - ubuntu` to switch to the ubuntu user.

#### `climorc aws ws code`
Open VS Code connected to a remote machine.

```bash
climorc aws ws code                    # Default workstation (USERNAME-ws)
climorc aws ws code --headnode         # Head node
climorc aws ws code my-workstation     # Specific workstation
climorc aws ws code -k                 # Use default SSH key
climorc aws ws code --key-path ~/.ssh/x # Use custom SSH key
```

**Options:**
- `--key, -k`: Use direct SSH with the default key (`~/.ssh/acme-cesm-parallelcluster`)
- `--key-path`: Use direct SSH with a custom key path (implies `--key`)
- `--headnode`: Connect to head node instead of workstation

#### `climorc aws ws start`
Start a stopped workstation, optionally changing instance type.

```bash
climorc aws ws start                              # Start USERNAME-ws
climorc aws ws start --instance-type r5.4xlarge   # Change instance type
climorc aws ws start my-workstation               # Specific workstation
```

#### `climorc aws ws stop`
Stop a running workstation (preserves data).

```bash
climorc aws ws stop                    # Stop USERNAME-ws
climorc aws ws stop my-workstation     # Specific workstation
```

#### `climorc aws ws destroy`
Permanently delete a workstation.

```bash
climorc aws ws destroy                 # Destroy USERNAME-ws
climorc aws ws destroy my-workstation  # Specific workstation
```

#### `climorc aws ws upload`
Upload files to a workstation or head node.

```bash
climorc aws ws upload ./file.txt                    # To USERNAME-ws
climorc aws ws upload ./file.txt /custom/path/      # Custom destination
climorc aws ws upload ./file.txt --headnode         # To head node
climorc aws ws upload ./file.txt -m other-ws        # To specific workstation
```

#### `climorc aws ws download`
Download files from a workstation or head node.

```bash
climorc aws ws download /path/to/file.nc            # From USERNAME-ws
climorc aws ws download /path/file.nc ./local.nc    # Custom local path
climorc aws ws download /path/file.nc --headnode    # From head node
climorc aws ws download /path/file.nc -m other-ws   # From specific workstation
```

#### `climorc aws ws list`
List all workstations.

```bash
climorc aws ws list
```

#### `climorc aws ws setup-claude`
Copy Claude Code credentials to a workstation.

```bash
climorc aws ws setup-claude                    # Default workstation (USERNAME-ws)
climorc aws ws setup-claude my-workstation     # Specific workstation
```

## Storage Architecture

### FSx for Lustre (`/shared`)
High-performance parallel filesystem shared across all cluster nodes:
- **Capacity**: 1.2 TB (expandable)
- **Performance**: Optimized for HPC workloads
- **S3 Integration**: Auto-imports from `s3://acme-cesm-data/cesm-input`

### S3 Bucket (`acme-cesm-data`)
Persistent storage for input data and archived output:
- **Input**: `/cesm-input` prefix - CESM input datasets
- **Output**: `/output` prefix - Archived model results
- **Scripts**: `/scripts` prefix - Initialization scripts

### Head Node S3 Mount (`/home/ubuntu/cesm-output`)
The entire `acme-cesm-data` S3 bucket is mounted via s3fs at `/home/ubuntu/cesm-output` on the head node, providing direct filesystem access to all input data and archived output without explicit sync commands.

## CESM Task Configuration

### Compset Types
| Type | Description | Example |
|------|-------------|---------|
| B | Fully coupled (all components active) | B1850, BHIST |
| F | Atmosphere-only (data ocean/ice) | FHIST, F2000climo |
| I | Land/ice-only (data atmosphere) | I2000Clm50Sp |
| G | Ocean/ice-only | G1850ECO |

### Resolution Recommendations
| Resolution | Compset | Recommended Nodes | Total Tasks |
|------------|---------|-------------------|-------------|
| f45_g37 | B | 1-2 | 192-384 |
| f19_g17 | B | 2-4 | 384-768 |
| f09_g17 | B | 4-8 | 768-1536 |
| f19_g17 | F | 1-2 | 192-384 |
| f09_g17 | F | 2-4 | 384-768 |

## Default Configuration

| Setting | Value |
|---------|-------|
| AWS Region | derived from the cluster's `zone` in `clusters.yaml` |
| AWS Profile | acme |
| Cluster Name | `cesm-<code><zone-letter>-dev` / `-prod` (derived) |
| Head Node | c5.2xlarge (100 GB root) |
| Compute: `production` (default) | the cluster's `compute:` type (required; no default), 0-50 nodes, 50 GB root |
| Compute: `hpc7a-48xl` | hpc7a.48xlarge (0-50 nodes, 50 GB root) |
| Compute: `hpc6a-48xl` | hpc6a.48xlarge (0-50 nodes, 50 GB root) |

Core counts per instance type are in [`climorc/machines.py`](../climorc/machines.py).
| Workstation Default | t3.xlarge |
| SSH User | ubuntu |
| FSx Mount | /shared |

## Troubleshooting

### SSM Connection Issues

```bash
# Check if SSM plugin is installed
session-manager-plugin --version

# Verify AWS credentials
aws sts get-caller-identity --profile acme

# Check if instance has SSM agent running (on instance)
sudo systemctl status snap.amazon-ssm-agent.amazon-ssm-agent
```

### Cluster Not Responding

```bash
# Check cluster status
pcluster describe-cluster --cluster-name <cluster> --region <region>

# View CloudWatch logs
aws logs describe-log-groups --log-group-name-prefix /aws/parallelcluster
```

### SLURM Job Issues

```bash
# Check job status
squeue -u $USER

# View job output
cat /shared/cesm/logs/cesm-run-<job_id>.out

# Check node status
sinfo -N -l
```

### FSx Mount Issues

```bash
# Check FSx mount
df -h /shared
mount | grep fsx

# Check FSx data repository status
aws fsx describe-data-repository-associations --region <region>
```

## Cost Optimization Tips

1. **Scale to zero**: Compute nodes automatically terminate when idle
2. **Stop workstations**: Use `ws stop` instead of `ws destroy` to preserve data while stopping billing
3. **Right-size instances**: Use `ws start --instance-type` to match workload requirements
4. **Monitor usage**: Check AWS Cost Explorer for ParallelCluster costs

## Further Documentation

- [terraform/cesm-hpc/ARCHITECTURE.md](terraform/cesm-hpc/ARCHITECTURE.md) - Detailed infrastructure documentation
- [AWS ParallelCluster Documentation](https://docs.aws.amazon.com/parallelcluster/)
- [CESM User Guide](https://escomp.github.io/CESM/versions/cesm2.2/html/)
