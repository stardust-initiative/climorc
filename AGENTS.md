# AGENTS.md - AI Assistant Guide for climorc

Guidance for AI coding assistants (Claude Code, Gemini CLI, and others) working on this
repo. Tool-specific entrypoints (e.g. `CLAUDE.md`) point here. This file covers
**how to work on climorc effectively**; user-facing usage lives in the READMEs (see below).

## Project Overview

**climorc** is a CLI tool for managing CESM (Community Earth System Model) workloads on
cloud HPC infrastructure — AWS ParallelCluster and GCP Cluster Toolkit. It handles cluster
lifecycle, analysis workstations, CESM case workflows, image building (Packer), and infra
deployment (Terraform).

For anything user-facing — CLI command reference, prerequisites, deploy-key setup, the
CESM run workflow, storage layout, and troubleshooting — read the READMEs first; don't
re-derive it:

- [README.md](README.md) — overview + full `climorc` CLI reference
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md) — full configuration reference (every var + where it belongs)
- [aws/README.md](aws/README.md) — AWS setup, workflow, command reference, troubleshooting
- [gcp/README.md](gcp/README.md) — GCP setup, workflow, command reference, troubleshooting
- [aws/terraform/cesm-hpc/README.md](aws/terraform/cesm-hpc/README.md) — AWS infra deep dive
- [gcp/terraform/cesm-hpc/README.md](gcp/terraform/cesm-hpc/README.md) — GCP infra deep dive
- [docs/observability.md](docs/observability.md) — what every cluster emits (logs, metrics, job records) and where
- [docs/cost.md](docs/cost.md) — how a job's and a cluster's cost is worked out from those signals, and the bill

Admin operations (image builds, cluster lifecycle, deploy keys) are `climorc`
sub-commands — `climorc {aws,gcp} cluster`, `climorc {aws,gcp} image`, and
`climorc {aws,gcp} deploy-key`. Everything is the CLI: `climorc --help` and each
sub-app's `--help` are the full list. IaC validation is `pre-commit run --all-files` + CI.

## Directory Map

**Observability & cost**: climorc emits signals, it does not run a monitoring stack.
[docs/observability.md](docs/observability.md) is the contract — every log stream,
metric, job record and label, and where each lands on each cloud. The pieces: the
collector template `shared/observability/otelcol/collector.yaml.j2` (one per cloud,
controller only, no credentials), the `observability-config` and `job-records` Ansible
roles, the `observability` Terraform module on both clouds (destinations + IAM), and
the per-cluster budget root `{aws,gcp}/cost-monitoring/deployments/cluster`. Generic
logs and GCP host metrics are left to each cloud's own agent (Ops Agent,
ParallelCluster CloudWatch); don't re-ship them. Change the template and the doc
together — `tests/test_otelcol_config.py` checks one against the other.

Both clouds mirror the same Terraform module layout under `terraform/cesm-hpc/modules/`
(`networking`, `iam`, `storage`, `cluster`, plus cloud-specific ones); shared CESM XML
configs live in `terraform/cesm-hpc/configs/`, and the gcluster blueprint templates
(`multi`, `h4d`) in `gcp/terraform/cesm-hpc/blueprints/`. Explore the relevant subtree
rather than relying on an exhaustive map here.

**Deployment roots are rendered, not written.** `climorc/workspace.py` builds a
cluster's Terraform root, blueprint and Ansible inventory from its `clusters.yaml`
entry into `$CLIMORC_WORKSPACE` (default `~/.cache/climorc/workspace`) whenever a
lifecycle command needs one, so a config repo is a single YAML file.
The roots that are not clusters (bucket-sync, cost, workstations) are rendered the
same way by `climorc/roots.py` into `<workspace>/roots/`, with inputs from
`terraform/<root>/` in the config root, and applied with `climorc tf`. A root must
have a remote backend (the workspace is a cache), and its `.tf` files must be in
pyproject's `force-include`; tests fail otherwise. The AWS account bootstrap
(`aws/terraform/bootstrap-account-access.tf`) is deliberately not one of them: it
grants account-wide admin and is run once by hand (docs/aws-account-bootstrap.md).
`tests/test_render.py` renders the fictional registry `tests/data/clusters-fixture.yaml`
(made-up org, project and zones, covering every form the renderer supports) and
compares every file and symlink with `tests/snapshots/`. The repo carries no
per-cluster deployment directories or inventories: every root is rendered from
`clusters.yaml`. An entry that names a `deployment_dir`/`ansible_inventory` is used as
written instead (the older schema).

> **The snapshot makes every change to rendered infrastructure visible in review.**
> After an intended change to a template or the renderer, refresh it with
> `UPDATE_SNAPSHOTS=1 uv run pytest tests/test_render.py` and review
> `git diff tests/snapshots` as part of the change. An unintended change fails the test.

Two rules for changing the renderer, both learned the hard way:

- **The renderer is a schema for the deployment directory.** Anything a root needs has
  to be taught to `render_deployment`, and forgetting is *silent* — the cluster comes
  up missing it and nothing errors. Add the file to the fixture's coverage so the
  snapshot records it.
- **Prefer a generic hook to a new branch.** `tfvars:` (Terraform inputs),
  `blueprint_vars:` (gcluster vars), `extra_files:` (one-time `moved.tf` state migrations) and
  `patches:` (vendored slurm-gcp fixes) already cover per-cluster variation. Reach for
  a template edit only when the *architecture* differs, because a template is shared by
  every cluster of that shape.

**Aliases** are defined by your `clusters.yaml` (an alias is any name; `-dev` marks a
dev cluster). `climorc clusters list` shows them. `clusters.yaml.example` is a
placeholder template that climorc never loads; the test suite's registry is the
fictional `tests/data/clusters-fixture.yaml`.

## Issues & Branching

- **Issues are tracked in GitHub Issues**: https://github.com/stardust-initiative/climorc/issues
- Branch off `main`: `USERNAME/short-kebab-description` (e.g. `jdoe/gcp-partition-default`).
- Reference the issue in commits/PRs (e.g. `Fixes #123`). PRs target `main`.

## Credentials

**Never expose credential material.** Access tokens, refresh tokens, private keys and
credential-file contents must not appear in tool output, chat, logs or evidence bundles.
Do not dump the environment or enable shell tracing around credential operations, and do
not use raw token extraction (`gcloud auth print-access-token`, `... application-default
print-access-token`) as a troubleshooting shortcut. Where a check genuinely needs to know
whether a credential works, use its **exit status** and discard the output — that is what
`climorc doctor`'s ADC check does.

Prefer supported credential discovery (ADC for Terraform and Packer) over reading
credentials yourself. Exclude credentials from any diagnostic bundle you share.

**Two credentials, not one.** They expire independently, and on an org with a reauth
policy they expire often:

| command | what it refreshes | who uses it |
| --- | --- | --- |
| `gcloud auth login` | gcloud CLI credentials | `gcloud` commands |
| `gcloud auth application-default login` | Application Default Credentials | **Terraform, Packer** |

`climorc gcp login` runs both. `climorc doctor` checks both, as separate lines — a green
`GCP auth` with a failing `GCP ADC` means image builds and deploys will fail while
`gcloud` itself looks fine (#248).

**If authentication fails, stop and ask the operator** to complete the supported login
flow. Do not work around it and do not bypass organization authentication policies.
Displaying a configured account does not establish that authentication works: verify with
a relevant read-only operation and report identity and status only.

A separate unrecorded terminal keeps the login *interaction* out of the agent transcript,
but it does **not** isolate the resulting credentials from an agent running as the same OS
user. Operators should not paste authorization codes into chat.

## Cluster Lifecycle

**Applies only when creating or destroying a cluster** — two independent admin operations
with arbitrary scientist job activity in between. Day-to-day usage (a running cluster + job
submission) is unchanged; follow the READMEs. There are two separate, agent-oriented
runbooks (neither covers job execution):

- [docs/cluster-create.md](docs/cluster-create.md) — bring a cluster up and confirm it's
  ready to receive jobs.
- [docs/cluster-teardown.md](docs/cluster-teardown.md) — destroy a cluster with all
  guardrails.

A brand-new cluster (no deployment dir yet) must first be scaffolded — deployment
directory + `clusters.yaml` entry + Ansible inventory — before `deploy` works; that
one-time step is [docs/new-deployment.md](docs/new-deployment.md). Declaring a cluster
in `clusters.yaml` alone does **not** generate any Terraform; the registry only points
`climorc` at a deployment that must already exist.

Two teardown rules: never destroy a cluster without a passing `cluster-teardown-check` (it
gates on active Slurm jobs + unsynced cases — the only data lost on destroy is unsynced
output on ephemeral Lustre), and **prod teardown requires human confirmation** (prod is
shared; AWS prod has no destroy target by design).

## Vendored slurm-gcp Patches (GCP only)

GCP clusters run Google's `slurm-gcp` Python (`slurmsync.py`, `util.py`, `resume.py`, …)
that ships **inside the `gcluster` binary**. When we must fix a bug in that code before
Google does, the fix lives as a patch file in
[`gcp/terraform/cesm-hpc/patches/`](gcp/terraform/cesm-hpc/patches/) — see that
directory's README for the full contract. Read this section before touching anything
under `patches/`, `deploy.sh`'s `apply_slurm_gcp_patches`, or a `patches:` entry in
`clusters.yaml`.

**This is a fork, held as a diff.** Every patch is a maintenance liability, so the rule is
simple: **a patch must be upstreamed or retired.** Open the upstream PR first, link it from
the patch header, and delete the patch the moment the fix lands in a Toolkit release.

### How a patch reaches a cluster

```
gcluster create   →  unpacks slurm-gcp into gcluster-out/<deployment>/_modules/embedded/…/slurm_files/scripts/
deploy.sh         →  applies <deployment>/patches/*.patch to that directory     ← the patch lands here
terraform apply   →  archive_file zips that dir into slurm-gcp-devel{,-controller}.zip in the cluster's GCS bucket
VM boot           →  the instance-template startup script downloads that zip and `unzip -o`s it over /slurm/scripts
```

`gcluster create` regenerates `_modules/embedded/` from the binary on every run, which is
why patches are re-applied each time rather than committed into the tree.

### Reboot semantics — counter-intuitive, get this right

The VM startup script downloads the zip and unzips it **on every boot**, *before* its
"Slurm was previously configured, quitting" early-return. Therefore:

- **A reboot re-applies the patch.** It does not wear off. So does a replaced controller,
  and so does every compute node created later.
- **The unit of persistence is the GCS object**, not the VM disk and not the image.
- **A new zip only takes effect on the next boot of that VM.** After deploying a patch
  change to a *running* cluster, reboot the controller (or unzip by hand) or nothing changes.
- A live hand-edit to `/slurm/scripts/*.py` is fine for a quick experiment and is **lost on
  reboot** — never leave a fix living only there.

### Do NOT try to deliver these another way

Both alternatives look reasonable and are wrong; the reasoning is here so nobody re-derives it:

- **Baking into the Packer image does not work.** The boot-time `unzip -o` overwrites
  `/slurm/scripts` from the bucket, so an image-baked edit is clobbered on first boot.
- **Ansible (`cluster configure`) is the wrong layer.** It runs once against the controller
  and the next reboot reverts it, and compute nodes carry their own copy of these scripts
  and are not in that loop. Our Ansible layer configures CESM, not vendor code.
- Pointing a blueprint at a fork of the Toolkit, or maintaining a custom `gcluster` build
  (which is what upstream tells you to do — *"using embedded modules with local paths is no
  longer supported; use embedded path and rebuild gcluster binary"*), are both far heavier
  than a small diff that CI verifies.

### Rules

- **Opt-in per cluster**, via `patches: [<file>.patch]` in the cluster's `clusters.yaml`
  entry, so a fix rides dev before prod. `climorc/workspace.py` links the named patches
  into the rendered deployment root; a patch sitting in the shared dir that no entry
  names reaches nothing, and a name that does not exist is a hard error.
- **A patch that no longer applies fails the deploy, loudly.** Deliberate: a Toolkit upgrade
  that rewrote the target is exactly when silently deploying an unpatched cluster would
  reintroduce the bug. Rebase it or delete it — never skip it.
- **Pin the upstream text in a test.** `tests/shell/deploy_sh.bats` carries the patched
  functions verbatim, so an upstream rewrite surfaces in CI rather than on a cluster.
- **Verify on the cluster, not just in the pipeline.** The readiness checks in
  [docs/cluster-create.md](docs/cluster-create.md) assert the patch is live on the
  controller. That is what catches the one real bypass: running `gcluster` by hand instead
  of through `deploy.sh` re-uploads a stock zip.

### Current patches

| patch | issue | upstream |
|---|---|---|
| `slurm-gcp-topology-no-restart.patch` | #208, #219 (pre-release tracker) | [cluster-toolkit#6236](https://github.com/GoogleCloudPlatform/cluster-toolkit/pull/6236) |

Toolkit PR #4609 (2025-09-05) moved an unconditional `systemctl restart slurmctld` into the
shared `scontrol_reconfigure()` helper. Its second caller, `update_topology()`, fires on
**every node power-up**, so the controller restarts once per autoscale event (dozens of times a day on a busy cluster), and
a node registering within 300 s of a restart is falsely flagged `not responding` and its job
requeued. The patch restores the pre-#4609 plain `scontrol reconfigure` for the topology path
only; the config/node-set path keeps its restart.

## Cross-Environment Consistency

When making any change, strive for consistency between environments (dev/prod) and cloud
providers (AWS/GCP), unless an insane abstraction would be required:

- **Naming**: resource/bucket/secret names follow the same pattern across clouds and envs
  (e.g. `{deployment_name}-scripts-checksums`, `{prefix}-model-data-<code><zone-letter>[-dev]`).
- **No per-region config files**: anything that differs between clusters is derived
  from the cluster's `clusters.yaml` entry at render time. On GCP the CIME XML
  (including `config_batch.xml`) is rendered from the partition list, so its queues
  follow the cluster rather than a file per region.
- **Terraform**: deployments use symlinked shared templates (`deployment-main.tf`), not
  duplicated files. Per-deployment differences belong in `terraform.tfvars`.
- **Packer**: consistent naming (`cesm-slurm.pkr.hcl` on both clouds).
- **Scripts**: cloud-agnostic scripts live in `shared/scripts/`; cloud-specific behavior is
  handled via runtime detection, not separate scripts.
- **Module structure**: AWS and GCP module trees mirror each other where the cloud concepts
  are equivalent.

If you change one cloud or environment, check whether the equivalent change belongs in the
other. **When in doubt, match the GCP pattern** — it was designed more recently and is cleaner.

> **Provisioning is Ansible** (`shared/ansible/` + per-cloud `{aws,gcp}/ansible/`),
> invoked **via the CLI** — `climorc {aws,gcp} cluster configure <alias>` runs
> `playbooks/site.yml` against a controller, and `climorc {aws,gcp} cluster deploy
> <alias>` chains it after `terraform`/`gcluster deploy`. It is **not** invoked by
> Terraform provisioners. At boot, the baked image runs a **pure-stub**
> `init_cesm.sh` (create `/shared/cesm`, install CESM, stop); Ansible installs everything
> else (operator scripts, CIME configs, `/etc/profile.d` env, observability). The
> pre-Ansible script-mirror bootstrap was retired in #94, so a head-node rebuild must be
> followed by a `climorc {aws,gcp} cluster configure <alias>` run. See
> [shared/ansible/README.md](shared/ansible/README.md).

## Test Mandate

When modifying the files below, you **MUST** add or update the relevant tests in the same change:

| Changed files | Required tests | How to run |
|---|---|---|
| Shell scripts (`**/scripts/*.sh`, `**/bakery/**/*.sh`) | Bats in `tests/shell/` | `./tests/bats/bin/bats tests/shell/ --recursive` |
| Terraform (`{aws,gcp}/terraform/cesm-hpc/*.tf`) | `terraform validate` + tflint | `terraform -chdir=<dir> init -backend=false && terraform -chdir=<dir> validate` |
| Packer (`**/*.pkr.hcl`) | `packer validate` | `cd <dir> && packer init <file> && packer validate <file>` |
| Python (`climorc/**/*.py`) | pytest in `tests/` | `uv run pytest tests/ -v` |

`pre-commit run --all-files` runs all Terraform + Packer validation locally (CI
validates on every PR via `.github/workflows/infra.yml`). Pre-commit hooks (ruff,
pytest, bats, terraform/packer validate) run on matching staged files — install
with `uv run pre-commit install`. Shared bats fixtures: `tests/shell/helpers.bash`.

**Infra/script/config/storage changes** must also pass the **end-to-end test** — deploy a
cluster (or use a running one) and run an X-compset CESM job through to object-store sync:
[docs/aws-e2e-test.md](docs/aws-e2e-test.md) (AWS ParallelCluster) and
[docs/gcp-e2e-test.md](docs/gcp-e2e-test.md) (GCP Cluster Toolkit). Run the test on the
cloud(s) your change touches.

## Development Patterns

- **CLI**: modular Typer apps — each command module defines `app = typer.Typer()`;
  `climorc/app.py` wires them with `add_typer()`. Rich console singleton in
  `climorc/utils/console.py`. Subprocess out to `aws`/`gcloud`/`packer`/`terraform`.
  SSM (AWS) / IAP (GCP) for keyless SSH. Follow the existing module for a new command.
- **Centralized config** lives in `climorc/config.py` (cluster configs, partitions, sync
  jobs) — update it when partitions, tasks-per-node, or aliases change.
- **Updating head-node scripts**: source in `shared/scripts/` (cloud-agnostic) or
  `{aws,gcp}/terraform/cesm-hpc/scripts/` (cloud-specific). **Ansible** installs them to
  `/usr/local/bin/` (the `cesm-helpers` role, from the repo) — there is no longer a
  cloud-storage script mirror (retired in #94). To update a running cluster, edit the
  source and re-run `climorc {aws,gcp} cluster configure <alias>` (or edit in place via
  SSM/IAP for a one-off).

### Mods Repo Convention

(User-facing contract: [docs/cesm-mods.md](docs/cesm-mods.md).)

A mods repo uses a convention-based overlay under `src/`: `cam/` mirrors the CAM component
dir (`components/cam/`), `case/` overlays the CESM case dir (e.g. `SourceMods/src.cam/`),
`util/` is developer tooling (not applied). `apply-cesm-mods` restores CAM from
`/shared/cesm/cam-stock-snapshot.tar.gz`, copies `src/cam/*` (only files that already exist
in CAM — avoids preprocessor conflicts) and `src/case/*` (additive). Usage and flags:
`apply-cesm-mods --help`. The default repo is `$CESM_MODS_GH_ORG/cesm-mods.git`
(`CESM_MODS_GH_ORG` defaults to the `myorg` placeholder); override the repo with
`-r <url|alias>` or `CESM_MODS_REPO`, and the ref with `-b` (default `CESM_MODS_REF`,
else `main`). The mods defaults are **cluster configuration, not code**: the
`cesm_mods:` block in `clusters.yaml` (`gh_org`, `repo`, `secret`, `ref`, `aliases:
{name: {url, secret?}}`), top level for every cluster, merged per cluster (scalars
replace, aliases merge by name). Path: `registry.resolve_cesm_mods` (validated, onto
the normalized cfg) → `utils.run.cesm_mods_env(cfg)` → `CLIMORC_CESM_MODS_*` env on the
`ansible-playbook` call of `cluster configure` **for that cluster only** →
`cesm-common` → `/etc/profile.d/cesm-mods.sh` as `CESM_MODS_GH_ORG` / `_REPO` /
`_DEFAULT_SECRET` / `_REF` / `_ALIASES` (`name=url[#secret]`, space separated). The
`.env` `CLIMORC_CESM_MODS_*` settings are a deprecated fallback (warned) used only
when clusters.yaml declares no `cesm_mods`. Never hardcode an org repo in the
script. Secret precedence: `-s`/hand-set `CESM_MODS_SECRET` > alias `#secret` >
`CESM_MODS_DEFAULT_SECRET` (default repo only) > `cesm-github-deploy-key`. `-r` that is
neither a URL nor an alias fails before any secret fetch or clone change.

**Adding a new mods repo**: create a GitHub deploy key and store the private key in both
AWS Secrets Manager and GCP Secret Manager (see "Deploy Key Setup" in
[aws/README.md](aws/README.md) and [gcp/README.md](gcp/README.md)), grant the head/compute
node access (AWS: automatic, or `secrets:` for one outside cesm_mods), add an alias entry
(`<name>: {url: ..., secret: ...}`) under `cesm_mods.aliases` in `clusters.yaml`, and run
`climorc {aws,gcp} cluster configure <cluster>` on each cluster.
`climorc {aws,gcp} deploy-key create --file <key> --name <secret>` stores the key.

### Changing the Default GCP Partition

Change it **in place** on the running controller — do **not** redeploy. Then update the repo
so future deploys match.

1. On the controller: edit `/etc/slurm/cloud.conf` (move `Default=YES`), `scontrol
   reconfigure`, verify with `sinfo` (default has `*`).
2. Update the system batch config `/shared/cesm/cime_config/config_batch.xml` **and every
   existing user's `~/.cime/config_batch.xml`** (CESM copies it per-user on first case
   setup, and the local copy wins).
3. Update the repo: the blueprint templates `gcp/terraform/cesm-hpc/blueprints/{multi,h4d}.yaml`
   (`is_default`, or the cluster's `partitions:` default in `clusters.yaml`),
   `climorc/config.py`
   (`cluster_tasks_per_node`), and the suggest-tasks help text in `climorc/gcp/cesm.py`.

### CESM Versions (side-by-side 2.1.5 + 2.2.0)

Clusters run **two CESM versions side-by-side** (issue #159). 2.1.5 (`/shared/cesm/CESM2.1.5/`,
machine `gcp-cluster-toolkit` / `aws-pcluster`) is the default, installed at boot by the
`init_cesm.sh` stub. 2.2.0 (`/shared/cesm/CESM2.2.0/`, machine `gcp-cluster-toolkit-cesm22` /
`aws-pcluster-cesm22`) is CAM6.3 (SE/CSLAM/VR high-res grids), installed **by Ansible** (the
`cesm-install` role, tag `cesm220`) — additive, 2.1.5 untouched.

- `setup_cesm.sh` is version-parameterized (`CESM_VERSION`, default 2.1.5, byte-identical).
  It repairs the dead cosp2 GitHub-svn external (tolerant checkout → git repopulate → drop
  `[cosp2]` via `assume-unchanged` → re-run). `set_case_env.sh` / `sync_output.sh` honor
  `CESM_VERSION`.
- **Every CIME config keyed by `MACH` needs a `-cesm22` block** — `config_machines*`,
  `config_batch*`, `config_compilers` — or a 2.2.0 case fails (no machine / no queues / PIO
  link error). Keep the `-cesm22` compiler flags verbatim-identical to the base machine
  (esp. `-march=znver3` #91, `-lnetcdff`).
- Mods (`apply-cesm-mods` etc.) are still 2.1.5-only. Validated on GCP; AWS mirrored
  but **untested**. Usage: per-cloud READMEs.

## Cluster Helper Scripts

Pre-installed in `/usr/local/bin/` on both AWS and GCP clusters: `sync-input`,
`apply-cesm-mods`, `snapshot-cam`, `restore-cam`, `sync-cesm-data` (with `--verify` /
`--cleanup`), `view-sync-logs`. Each takes `--help`. `restore-cam` is the CAM-restore
step of `apply-cesm-mods` on its own (no mods clone/overlay) — restores the shared CAM
tree to stock so a subsequent build compiles pure, unmodded CESM. Sources live in `shared/scripts/` and the per-cloud
`terraform/cesm-hpc/scripts/` directories. `cluster-teardown-check` is also installed but
is **teardown-only and opt-in** — not part of the run workflow (see Cluster Lifecycle).

## Plans

Document complex/risky changes as a numbered plan (overview, impact, prerequisites, steps,
verification, rollback) before executing:

```
.claude/plans/YYYYMMDD-HHMMSS-description.md
```

Use plans for infra migrations, major config changes, and multi-step operations with data-loss risk.
