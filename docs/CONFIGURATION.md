# Configuration Reference

`climorc` ships with **neutral defaults** and no baked-in organization identity.
Everything organization- or account-specific — your naming prefix, cloud account
IDs, project IDs, buckets, and cluster topology — is supplied by you through a
handful of **gitignored** local files. This page is the map of every one of those
surfaces: what it configures, and where each value belongs.

Nothing here is a secret store. Cloud credentials are resolved at runtime from
the provider credential chain (AWS profiles / GCP ADC) and long-lived secrets
(deploy keys) live in cloud secret managers, never in the
repo. See [SECURITY.md](../SECURITY.md).

## The five configuration surfaces

| Surface | File (gitignored) | Template (tracked) | Drives |
|---|---|---|---|
| **CLI runtime config** | `.env` | [`.env.example`](../.env.example) | the `climorc` CLI — `CLIMORC_*` env vars |
| **Cluster registry** | `clusters.yaml` | `clusters.yaml.example` | which clusters exist (CLI) |
| **Bucket-sync registry** | `bucket-sync.yaml` | `bucket-sync.yaml.example` | data-sync jobs (CLI **and** Terraform) |
| **Infra inputs** | `terraform.tfvars` (non-cluster roots) | `terraform.tfvars.example` | Terraform (`terraform apply`) |

Cluster Terraform roots and Ansible inventories have no file of their own: both are
rendered from the cluster's `clusters.yaml` entry into the workspace.

Admin operations (image builds, cluster lifecycle, deploy keys) are `climorc`
sub-commands driven by these same surfaces — there is no separate admin-config
file. Terraform remote state also has a **backend** config — normally nothing to
create, see [Terraform backends](#terraform-backends).

`climorc init` writes `.env` and `clusters.yaml` for you, and `climorc clusters add
--write` / `climorc clusters discover --save` fill in the registry. The tracked
`*.example` files are placeholder templates that document the schema; climorc never
loads them, so with no registry there are no clusters.

If you keep `.env` in a (private) config repo so a team shares it, put secrets in a
gitignored `.env.local` next to it. Values there override `.env`.

> **GCP Ansible inventory note.** The `gcp_compute.yml` dynamic inventory needs
> the GCP project as a **literal** in its `projects:` list — the
> `google.cloud.gcp_compute` plugin does not template that field. So copy each
> `gcp_compute.yml.example` to `gcp_compute.yml` and set your project there. The
> project is *also* read from `CLIMORC_GCP_PROJECT` for the IAP-tunnel
> ProxyCommand (via `group_vars`, which *do*
> template), so set `CLIMORC_GCP_PROJECT` in `.env` too — `climorc` exports it to
> Ansible. Set the same project in both places.

## The master prefix

One variable, `CLIMORC_PREFIX` (Terraform: `prefix`), drives every
`{prefix}-*` name across the whole system — object-store buckets, Terraform
backends, and other org-specific resources — so naming stays consistent across
AWS, GCP, and both environments.

- **Default:** `myorg` — a deliberate placeholder. Bucket names are globally
  unique, so forgetting to set the prefix fails safely on a nonexistent `myorg-*`
  bucket rather than colliding with real data.
- **Set it once**, in `.env`. The CLI passes it to Terraform as `TF_VAR_prefix`
  and to Ansible as `CLIMORC_PREFIX`, so it is never restated per root.
- Generic `cesm-*` names are the **model**, not your org — they are *not*
  prefixed and stay as-is.

In the YAML registries **and** in Terraform `terraform.tfvars`, a `{prefix}` token
in a name value is resolved against `CLIMORC_PREFIX`, so you set the prefix once
and every name follows. See
[The org prefix and Terraform](#the-org-prefix-and-terraform).

## CLI runtime config (`.env` / `CLIMORC_*`)

The Python CLI reads settings from environment variables and a `.env` in your
**config root** (gitignored), powered by pydantic-settings. Resolution order,
highest priority first: **environment variable → `.env` → built-in default.**

### Where the config root is

`.env`, `clusters.yaml` and `bucket-sync.yaml` are looked up in the config root,
resolved in this order:

1. **`$CLIMORC_HOME`** — explicit, wins outright.
2. The nearest ancestor of **the directory you ran `climorc` in** containing any
   of `clusters.yaml`, `bucket-sync.yaml` or `.env` — a config repo you are in.
3. **`~/.config/climorc`** (`$CLIMORC_CONFIG_DIR`; `$XDG_CONFIG_HOME` is honoured),
   when it holds one of those files — the per-user home `climorc init` creates.
4. The climorc source tree itself.

Each file is looked up along that path on its own, so a repo holding only a `.env`
still reads `clusters.yaml` from `~/.config/climorc`. Commands that **write** config
(`climorc init`, `clusters add --write`, `clusters discover --save`) write into the
root from 1–3, else into `~/.config/climorc` — never into climorc's own tree.
[config-repo.md](config-repo.md) covers choosing between a home folder and a repo.

Anchoring on the invocation directory rather than on climorc's install location
is what lets your configuration live in **its own repository**: keep a config
repo holding `.env`, the registries and any hand-applied Terraform roots, run
`climorc` from anywhere inside it, and the tool picks it up. (3) keeps the
single-checkout workflow — clone climorc, configure it in place, run it there —
working with no setup. (4) is a checkout's convenience only: for an installed
climorc it is site-packages, which is why writes never go there.

climorc never falls back to the `.example` templates in its own tree. If you named
a root (`$CLIMORC_HOME`) and the config is not there, that is an error worth seeing,
not a reason to silently run against placeholder topology.

[`.env.example`](../.env.example) documents **every** variable with its default
and a description; `climorc init` writes the same commented `.env` into your config
root, so uncomment what you need there.
The variables are grouped by section; the section name is part of the env prefix:

| Section | Env prefix | Examples |
|---|---|---|
| Core | `CLIMORC_` | `CLIMORC_PREFIX`, `CLIMORC_HOME`, `CLIMORC_CLUSTERS_FILE`, `CLIMORC_BUCKET_SYNC_FILE` |
| AWS | `CLIMORC_AWS_` | `CLIMORC_AWS_DEFAULT_PROFILE`, `CLIMORC_AWS_DEFAULT_REGION`, `CLIMORC_AWS_S3_BUCKET` |
| GCP | `CLIMORC_GCP_` | `CLIMORC_GCP_DEFAULT_SERVICE_ACCOUNT`, `CLIMORC_GCP_DEFAULT_ZONE`, `CLIMORC_GCP_WS_DEFAULT_BUCKET` |
| Paths | `CLIMORC_PATH_` | `CLIMORC_PATH_WS_OUTPUT_DIR`, `CLIMORC_PATH_SHARED_CESM_DIR` |
| Sync | `CLIMORC_SYNC_` | `CLIMORC_SYNC_GCP_PROJECT` |
| CESM mods (**deprecated**) | `CLIMORC_CESM_` | `CLIMORC_CESM_MODS_GH_ORG`, `CLIMORC_CESM_MODS_REPO`, `CLIMORC_CESM_MODS_SECRET`, `CLIMORC_CESM_MODS_ALIASES` — moved to `cesm_mods:` in [`clusters.yaml`](#cesm-mods-cesm_mods). Honoured for one more release, with a warning, only for a cluster whose `clusters.yaml` declares no `cesm_mods`; see [cesm-mods.md](cesm-mods.md) |

Most `{prefix}-*` names (`CLIMORC_AWS_S3_BUCKET`, key name, …) are **composed
from `CLIMORC_PREFIX`** if you don't set them explicitly, so setting the prefix is
usually enough. Setting a specific bucket var overrides the composed default.

Nothing defaults to a particular region. The default region and zone, the
workstation's default bucket and its service account all come from
`clusters.yaml` (the default cluster's, or a cluster in the workstation's region);
the env vars above override them. With no registry, a command that needs a region
or zone asks for `--region`/`--zone`.

**Account-specific vars with an empty default** (you must set these, or leave the
matching feature unused):

| Variable | Purpose |
|---|---|
| `CLIMORC_AWS_DEFAULT_PROFILE` | AWS CLI profile. Empty = default credential chain (env vars / instance role). |
| `CLIMORC_GCP_DEFAULT_SERVICE_ACCOUNT` | Compute service-account email for GCP instances. |
| `CLIMORC_GCP_PROJECT` | GCP project for admin ops (cluster deploy/destroy, image build). Empty = falls back to the active `gcloud config` project. |
| `CLIMORC_SYNC_GCP_PROJECT` | GCP project that runs the Storage Transfer jobs. |

## Deployment registries (`clusters.yaml`, `bucket-sync.yaml`)

Your cluster and sync **topology** is yours, not the tool's, so it lives in
external YAML rather than being hardcoded. climorc ships each as a placeholder
`.example` template, which it never loads: with no registry there are no clusters.
Resolution: `$CLIMORC_CLUSTERS_FILE` → `clusters.yaml` in the config root (and the
analogous `$CLIMORC_BUCKET_SYNC_FILE` chain). See
[Where the config root is](#where-the-config-root-is). `climorc init`,
`climorc clusters add --write` and `climorc clusters discover --save` write
`clusters.yaml` for you.

### `clusters.yaml`

Declares the clusters `climorc` can address, per cloud. An entry names its zone and
anything that does not follow a convention; everything else is derived:

```yaml
prefix: acme                 # optional here — CLIMORC_PREFIX still wins
cesm_mods:                   # optional — apply-cesm-mods defaults, every cluster (below)
  repo: git@github.com:acme/cesm-mods.git
gcp:
  project: acme-cloud        # optional here — CLIMORC_GCP_PROJECT still wins
  default_cluster: <alias>
  clusters:
    <alias>:     {zone: <zone>, network: acme-vpc}
    <alias>-dev: {zone: <zone>, network: acme-vpc-dev, shape: h4d}
aws:
  profile: acme
  default_cluster: <alias>
  clusters:
    <alias>:
      zone: <availability-zone>
      partitions: [hpc7a.96xlarge, hpc6a.48xlarge]  # required: no default
      bucket: acme-cesm-data          # a name that predates the convention
      image: ami-0…                   # `clusters add` fills it
```

| Derived from the entry | Example |
| --- | --- |
| `cluster_name` | `cesm-<code><zone-letter>[-dev]` on both clouds, where `<code>` is a short region code; `clusters add` uses `<code><zone-letter>[-dev]` as the alias too. (AWS prod clusters built before 0.3 are `-prod`; pin `cluster_name:` for those.) |
| data bucket, GCP VPC and Lustre, AWS project name | from the zone under `naming: zonal`; see [Names and how many clusters a zone holds](#names-and-how-many-clusters-a-zone-holds) |
| Terraform backend key/prefix | `gcp/cesm-hpc/<code><zone-letter>` |
| gcluster blueprint | rendered from the declared `partitions:` (or the `shape:` shorthand — `multi`, `h4d`) |
| Ansible inventory + `group_vars` | rendered from the entry |
| tasks per node | **Physical cores** of the default partition (GCP) or the compute instance type (AWS), from `climorc/machines.py`. Cores, not vCPUs: on an SMT family the two differ, and CESM wants one rank per core |
| node ceilings | GCP prod 50/20/20, dev 5/5/5. AWS prod 50, dev 5, per queue |
| AWS partitions | **Required**: set `partitions:`. There is no default, because which types to run is a capacity and cost choice; `clusters add` fills them from what the zone offers. Core counts come from `climorc/machines.py`; a type not listed there is an error (or, for the default partition only, set `tasks_per_node:`) |
| AWS availability zone, project name, checksums secret | from `zone` and the naming conventions (no key pair unless `key_name:` is set) |

### Prod and dev

Every cluster is either **prod** or **dev** (`--dev`, an alias ending in `-dev`, or
`dev: true`), and they have different jobs:

- **prod** is where work runs: the cluster scientists submit to, sized for it (larger
  node ceilings) and kept stable.
- **dev** is where changes are tried first: a new image, partition set, Ansible role,
  patch or cluster setting goes to dev, is tested there, and only then to prod. It is
  small (low node ceilings) and may be destroyed and redeployed freely.

A zone holds **at most one prod and one dev cluster**, and that pair is the unit to
think in: one cluster to run on, one to test changes on. More capacity in a region means
another zone, with its own pair.

### Names and how many clusters a zone holds

An HPC cluster lives in one zone (its nodes, interconnect and Lustre are zonal), so its
resources are named after it. Under **`naming: zonal`** (top level of `clusters.yaml`)
every per-cluster name carries the cluster's ident, `<code><zone-letter>[-dev]`:

| Resource | Zonal name (e.g. `us-central1-a`, dev) |
| --- | --- |
| cluster | `cesm-usc1a-dev` |
| data bucket (both clouds) | `{prefix}-model-data-usc1a-dev` |
| GCP VPC / Lustre | `cesm-vpc-usc1a-dev` / `cesm-lustre-usc1a-dev` |
| AWS project name (prefixes IAM, security groups, GuardDuty) | `cesm-hpc-usc1a-dev` |
| Terraform state | `gcp/cesm-hpc/usc1a-dev`, `aws/cesm-hpc/usc1a-dev/…` |

That is why a zone holds one prod and one dev cluster, and why two zones of a region
can each hold a pair. `climorc gcp|aws init` and the first `clusters add` write
`naming: zonal`.

**`naming: regional`** is how climorc named things before 0.4.0, and what a registry
without the key gets, so an existing registry renders exactly as it did: the bucket
and GCP VPC carry only the region code (`{prefix}-model-data-usc1-dev`), Lustre and the
AWS project only the tier (`cesm-lustre-dev`, `cesm-hpc-dev`). A second cluster of the
same tier in the region would reuse the first one's bucket, so `clusters add` refuses
it. To move an existing registry over:

```bash
climorc clusters pin-names            # what it would pin
climorc clusters pin-names --write    # pin each cluster's current names, set naming: zonal
```

It writes each existing cluster's current `bucket`, `network`, `lustre_name` or
`project_name` into its entry (only the ones that would otherwise change), so nothing
that exists is renamed, and clusters added afterwards get zonal names. Renaming a live
bucket or VPC is never what you want: the bucket holds the data, and a VPC rename
replaces the cluster on it.

`clusters add` checks every one of these names against the clusters already in the
registry, under either scheme, and says which one clashes. It cannot see resources the
registry no longer lists: a retired cluster's bucket that still exists has to be pinned
(`bucket:`) or chosen around.

### Partitions, on both clouds

`partitions:` is the same on GCP and AWS: a list, or a mapping with per-partition options,
the default marked `default: true` (else the first). GCP keys are machine families
(`h4d`, `h3`, …); AWS keys are instance types (`hpc7a.96xlarge`, queue `hpc7a-96xl`), or a
queue name with a `type:`. Options: `default`, `max_nodes`; on AWS also `type` and
`compute_resource`, which pin the names of queues that already exist (renaming a queue
on a running ParallelCluster means stopping its compute fleet):

```yaml
gcp:  {clusters: {<alias>: {zone: <zone>, partitions: {h4d: {default: true}, h3: {}, c2d: {}}}}}
aws:
  clusters:
    <alias>:
      zone: <availability-zone>
      partitions:
        hpc7a.96xlarge: {default: true}
        hpc6a.48xlarge: {max_nodes: 10}
```

On AWS, `compute: <type>` is shorthand for `partitions: [<type>]`. The one difference
left is GCP's: a partition set must match a blueprint template (the RDMA wiring), while
AWS takes any set.

Every one of those accepts an explicit override (`cluster_name:`, `bucket:`,
`nodes: {h4d: 7}`, `controller:`, `lustre_name:`, `backend_key:` …), and
anything in `tfvars:` wins over a derived value, so a cluster that predates a
convention keeps the name it was built with.

**The keys an entry may set.** A key climorc does not read is rejected by name, with a
suggestion — a typo that silently does nothing is worse than one that stops you. The
data bucket in particular is `bucket:`, **not** `gcs_bucket:`: the latter is the
*normalized* field name climorc produces, so it is an easy thing to reach for, and it
used to be accepted and then ignored while the bucket was derived instead (#240).

| cloud | keys |
| --- | --- |
| both | `zone`, `region`, `dev`, `cluster_name`, `bucket`, `nodes`, `tasks_per_node`, `config_batch`, `extra_files`, `tfvars`, `cesm_mods` |
| GCP | `partitions`, `shape`, `default_partition`, `controller`, `image_family`, `network`, `subnetwork`, `lustre_name`, `slurm_label`, `project`, `patches`, `blueprint_vars`, `backend_prefix`, `gcluster_backend_prefix`, `config_machines` |
| AWS | `compute`, `profile`, `project_name`, `key_name`, `ssm_bucket`, `backend_key`, `scripts_checksums_secret_name` |

`tfvars:` and `blueprint_vars:` take arbitrary content by design — they are the escape
hatches to Terraform and to the blueprint, so their *contents* are never validated. An
entry that opts out of derivation entirely (`deployment_dir:`/`ansible_inventory:`) is
passed through untouched, as before.

**AWS keys that used to be `tfvars:`.** None of these needs hand-written Terraform any more:

| key | Terraform input | default |
| --- | --- | --- |
| (looked up) | `pcluster_role_arn` | the `ParallelClusterApiUserRole` output of the API stack |
| `image:` | `custom_ami_id` | `clusters add` writes the newest CESM AMI; pinned, since a ParallelCluster's AMI cannot change in place |
| (derived) + `secrets:` | `secret_names` | the `cesm_mods` deploy keys, then `secrets:` |
| `controller:` | `head_node_instance_type` | c5.2xlarge (GCP's `controller:` is the same idea) |
| `lustre_size:` | `fsx_storage_capacity` | 1200 GiB (on GCP, `lustre_size_gib`) |
| `accounting: true` | `create_accounting_db`, `enable_slurm_accounting` | off; `clusters add` writes `true` (`--no-accounting` to leave it out) |

**Slurm accounting on AWS.** Job history (per-job cost, attempts, steps, node events;
see [observability.md](observability.md#job-history-the-full-slurm-accounting-data-kept-for-good))
comes from Slurm accounting, which on AWS needs a database: a `db.t4g.micro` RDS MySQL
with 20 GB, about **$15 a month while the cluster exists** (≈$12 instance, ≈$2.50
storage, $0.40 secret; the same idle or busy) and **nothing after it is destroyed**: it
is in the cluster's own state and goes with it. What it held is already in the data
bucket. GCP keeps its accounting database on the controller, at no extra cost.
`clusters add` writes `accounting: true` for new AWS clusters; an existing entry is
never changed, because enabling accounting on a running cluster needs its compute
fleet stopped (`pcluster update-compute-fleet --status STOP_REQUESTED`, then deploy).

**Two clusters in one account.** The key pair (if `key_name:` is set), the Session Manager document with its
KMS key and log group, and GuardDuty exist once per account and region; the workstation
IAM role once per account. The first cluster creates them (the first prod cluster in
registry order, else the first; "account" means AWS profile). Every later cluster in the
same account and region reuses them, stages Session Manager transfers through, and reads
CESM input from, the first one's bucket. Its workstation role is
`ParallelClusterS3Access-<code><zone-letter>[-dev]`.

Anything else (`pcluster_ui_admin_email`, `slack_*`, `compute_root_volume_size`, ...)
still goes in `tfvars:`, which wins over every derived value, so an older name can be
pinned there. `climorc clusters
show <alias>` prints the expansion, and `climorc clusters render <alias>` writes the
resulting Terraform root and inventory into the workspace for inspection.

**Rendered, not committed.** Deployment roots and inventories are build artifacts,
written to `$CLIMORC_WORKSPACE` (default `~/.cache/climorc/workspace`) when a command
needs them. Both state layers are remote, so the workspace is disposable.

#### Files climorc writes

| What | Where | Override |
| --- | --- | --- |
| Cluster Terraform roots, blueprints, Ansible inventories | `~/.cache/climorc/workspace/<cloud>/` | `CLIMORC_WORKSPACE` |
| Non-cluster roots (`climorc tf`) | `~/.cache/climorc/workspace/roots/` | `CLIMORC_WORKSPACE` |
| Terraform providers, downloaded once for every root | `~/.cache/climorc/workspace/.terraform-plugins/` | `TF_PLUGIN_CACHE_DIR` |
| SSH host entries (`ws ssh`, `ws code`, `--controller`) | `~/.ssh/climorc_config`, included from `~/.ssh/config` | — |
| A registry from `clusters discover --save` | the config root, else `~/.config/climorc` | `CLIMORC_HOME`, `CLIMORC_CONFIG_DIR` |

Everything under the workspace can be deleted at any time; every root it holds keeps
its state in the `{prefix}-tfstate` bucket. `~/.ssh/climorc_config` is regenerated
host by host, the next time you connect to each one.

**Escape hatches, in increasing order of commitment.** The registry is meant to make
the common case short, not to become the only way to express a cluster:

| you need | reach for |
| --- | --- |
| a different value for something climorc derives | the override key (`cluster_name:`, `bucket:`, `nodes:`, `controller:` …) |
| a Terraform input the entry does not name | `tfvars:` — passed straight into `terraform.tfvars` |
| a different custom image family on one cluster | `image_family:` — overrides the default: `<gcp.image_family>-test` on a dev cluster (where builds land), `gcp.image_family` on prod (where `climorc gcp image promote` puts tested ones) |
| a **gcluster blueprint** var: Lustre size or tier, machine or disk type, the RDMA CIDR | `blueprint_vars:` — applied last, so it overrides derived values too |
| an extra Terraform file in the root (e.g. a one-time `import` block) | `extra_files:` — linked from `<cloud>/terraform/cesm-hpc/extras/` |
| a vendored slurm-gcp fix, on this cluster only | `patches:` — see **Vendored slurm-gcp Patches** in [AGENTS.md](../AGENTS.md) |
| a different mods repo, branch or alias on this cluster only | `cesm_mods:` — merged over the top-level block (below) |
| a topology the shapes do not cover (new partition kind, a login node, a different filesystem) | a **new shape template** — engineering, see [new-deployment.md](new-deployment.md) |
| to stop using the registry for this cluster entirely | **eject** (below) |

```yaml
<alias>-dev:
  zone: <zone>
  network: acme-vpc-dev
  shape: h4d
  blueprint_vars: {lustre_size_gib: 18000, lustre_throughput_tier: 500}
  patches: [slurm-gcp-topology-no-restart.patch]
```

`blueprint_vars` exists so that changing one cluster's Lustre tier does not mean
editing a shape template every cluster of that shape shares. If you find yourself
wanting to edit a template for a single cluster, that is the signal to use it.

**Ejecting.** A cluster can leave the rendered model permanently and keep its
directories forever:

```bash
climorc clusters render <alias>-dev            # prints where it wrote the root + inventory
cp -r <that root> deployments/<alias>-dev    # anywhere in your config root
```

then point the entry at what you copied:

```yaml
<alias>-dev:
  deployment_dir: deployments/<alias>-dev
  ansible_inventory: inventories/<alias>-dev/gcp_compute.yml
  # …the rest of the old-schema keys
```

From then on climorc renders nothing for it and you own those files. Nothing forces
the round trip back.

**Older registries keep working.** An entry that carries `deployment_dir` /
`ansible_inventory` — or that omits `zone` — is passed through untouched and its
hand-maintained directories are used as before.

Each cloud's **`default_cluster`** names the cluster every command acts on when
`--cluster/-c` is not given:

```yaml
aws:
  default_cluster: <alias>              # registry alias...
  # default_cluster: <cluster>         # ...or the full cluster_name; both resolve
  clusters:
    <alias>: {...}
```

Anywhere a cluster is named — `default_cluster`, `--cluster/-c`, or
`CLIMORC_{AWS,GCP}_DEFAULT_CLUSTER` — the alias and the full `cluster_name` are
interchangeable, since the alias is deliberately not derivable from the deployed
name (an alias is any name you choose; `cluster_name` follows the convention above).

#### CESM mods (`cesm_mods`)

What `apply-cesm-mods` defaults to on the cluster — the mods repo, its deploy key,
the default ref and `-r` aliases. Declared at the **top level** of `clusters.yaml` for
every cluster on both clouds, and optionally per cluster, merged over it (scalar keys
replace; `aliases` merge by name, the cluster's entry winning):

```yaml
cesm_mods:
  gh_org: git@github.com:acme                   # default repo = <gh_org>/cesm-mods.git
  repo: git@github.com:acme/acme-cesm-mods.git  # or name it outright (wins)
  secret: acme-cesm-mods-deploy-key             # deploy key for the default repo
  ref: main                                     # default -b
  aliases:
    extra: {url: git@github.com:acme/extra-mods.git, secret: extra-mods-deploy-key}
gcp:
  clusters:
    <alias>-dev: {zone: <zone>, cesm_mods: {ref: my-feature-branch}}
```

Keys: `gh_org`, `repo`, `secret`, `ref`, `aliases` (each `{url, secret?}`); all
optional, unknown ones rejected. `climorc {aws,gcp} cluster configure` resolves the
block for the cluster being configured and Ansible (`cesm-common`) writes it to
`/etc/profile.d/cesm-mods.sh`. Every `secret` must be readable by the cluster (AWS:
climorc grants it automatically). Full contract and validation rules:
[cesm-mods.md](cesm-mods.md). This replaces the deprecated `CLIMORC_CESM_MODS_*` `.env`
vars.

### `bucket-sync.yaml`

Declares which cluster outputs sync into the central sink bucket. This **one file
drives both sides**: the Terraform in `bucket-sync/` `yamldecode`s it to *create*
the Storage Transfer jobs, and `climorc bucket-sync` reads it to trigger/monitor
them. Jobs get stable custom names (`transferJobs/{prefix}-<alias>`), so the alias
is the only reference — no GCP-assigned IDs are ever stored. Set the `project`
field (or `CLIMORC_SYNC_GCP_PROJECT`) to the GCP project that runs the jobs.

## Infra inputs (Terraform `terraform.tfvars`)

A cluster root's inputs come from its `clusters.yaml` entry: everything derivable is
derived, and the rest goes in the entry's `tfvars:` block. Every other Terraform root
reads a gitignored `terraform.tfvars` and ships a tracked `terraform.tfvars.example`.
The roots and their key account-specific variables:

| Terraform root | Key account-specific inputs |
|---|---|
| AWS cluster (`clusters.yaml`) | `profile` and `zone`; `image:` (filled by `clusters add`). Everything else is derived or looked up; `pcluster_ui_admin_email` / `slack_*` go in `tfvars:` if you use them. |
| GCP cluster (`clusters.yaml`) | `project` and `zone`; the rest (`deployment_name`, buckets, service accounts) is derived and can be overridden in `tfvars:` |
| `bucket-sync/` | `prefix`, `project_id`, `aws_profile` |
| `aws/terraform/` (one-time account bootstrap) | `github_actions_sub` (`<org>:/<repo>:*`), `admin_email`, `admin_user_name` |
| `<cloud>-cost-<alias>` (per-cluster budget) | AWS: `budget_amount_usd`, `subscriber_emails`; GCP: `billing_account`, `budget_amount_usd` |

Per-cluster differences belong in the entry's `tfvars:`; the module trees
themselves are shared (symlinked templates). A Terraform `default` can't reference
another variable, so `{prefix}-*` names use the pattern
`default = ""` + a `locals` fallback to `"${var.prefix}-…"`.

> **Standing up a brand-new cluster** is one `clusters.yaml` entry; the end-to-end
> walkthrough is [docs/new-deployment.md](new-deployment.md).

## Terraform backends

Each deployable root has a `backend.tf` selecting remote state (S3 for AWS, GCS
for GCP). Backend blocks cannot interpolate variables, so every root uses
Terraform **partial configuration**: the tracked `backend.tf` carries only
deployment identity (the state `key`/`prefix`, region, encryption), and the
org-specific state bucket is supplied at `init` time.

**There is normally nothing to create.** The bucket is fully derivable — it is
`{prefix}-tfstate`, i.e. `CLIMORC_PREFIX` plus `-tfstate` — so
`climorc {aws,gcp} cluster deploy/destroy` passes it directly:

```
terraform -chdir=<root> init -input=false \
  -backend-config=bucket=<prefix>-tfstate \
  [-backend-config=region=<state bucket region>]           # s3 backends only
  [-backend-config=profile=<CLIMORC_AWS_DEFAULT_PROFILE>]   # s3 backends only
```

One S3 state bucket serves every AWS cluster, whatever its region, and S3 refuses a
request sent to the wrong region. So the backend's region is the bucket's, not the
cluster's: the default AWS cluster's region, where `climorc aws init` has you create
the bucket. Set `CLIMORC_TF_STATE_REGION` if the bucket is somewhere else.

On GCP the CLI exports the same value as `TFSTATE_BUCKET`, so `deploy.sh` places
the **gcluster** (cluster-layer) state in that bucket too — both state layers
come from one setting.

If your state bucket does not follow the convention, set `CLIMORC_TF_STATE_BUCKET`
in `.env` and everything above follows it.

### Roots that are not clusters

`bucket-sync`, the cost roots, the per-region ParallelCluster API
(`aws-pcluster-api-<region>`) and `gcp-workstations` go through
`climorc tf {plan,apply} <root>`, which passes the same backend settings. Their inputs
live in `terraform/<root>/` in your config root ([config-repo.md](config-repo.md#terraform-you-apply-by-hand)).

### Overriding a single root

If one root must diverge (a different bucket, extra backend keys), drop a
gitignored `backend.hcl` beside its `backend.tf` — copy the template at the repo
root (`backend.hcl.example`). **When present it wins outright** over the derived
values, for both `terraform init` and GCP's `deploy.sh`.

> **Migrating an existing checkout.** Because the bucket left `backend.tf`, each
> already-initialized root needs one `terraform init -reconfigure` (the CLI's
> deploy/destroy pass `-backend-config` for you; add `-reconfigure` the first
> time). This only rewrites the local `.terraform/` cache — remote state is
> untouched.

## The org prefix and Terraform

Terraform reads `TF_VAR_*` environment variables only, so the CLI bridges the
prefix across: every `climorc` subprocess gets **`TF_VAR_prefix`** set from
`CLIMORC_PREFIX`. Roots that declare `variable "prefix"` — both cluster
deployment roots and `bucket-sync` — therefore pick up your org prefix without it
being restated in each `terraform.tfvars`.

On top of that, name-shaped variables resolve a literal **`{prefix}`** template
against it, the same way `clusters.yaml` and `bucket-sync.yaml` do:

```hcl
# terraform.tfvars — no org name anywhere
gcs_data_bucket = "{prefix}-model-data-<code>"
s3_data_bucket  = "{prefix}-model-data-<code>-dev"
```

AWS additionally composes a conventional default when the variable is left empty:
`public_key_path` → `~/.ssh/{prefix}-cesm-parallelcluster.pub` and `s3_data_bucket` →
`{prefix}-cesm-data`. An empty `key_name` means no key pair: access is SSM.
Omit those lines entirely unless your deployment diverges from the convention.

Running Terraform by hand, outside the CLI? `export TF_VAR_prefix=<your-org>`
first, or set `prefix` explicitly in that root's `terraform.tfvars`.

## Admin operations (the `climorc` CLI)

Admin operations (image builds, cluster lifecycle, deploy keys) are `climorc`
sub-commands — `climorc {aws,gcp} cluster`, `climorc {aws,gcp} image`,
`climorc {aws,gcp} deploy-key`. They shell out to `aws`/`gcloud`/`gcluster`/
`terraform`/`ansible`, and the CLI composes their environment from your `.env`
settings, so ansible's `lookup('env', …)` and the cloud tools see the same values
— no separate admin-config file. The relevant `CLIMORC_*` vars:

| Variable | Purpose |
|---|---|
| `CLIMORC_PREFIX` | Org prefix; injected into every admin subprocess (ansible `lookup('env', 'CLIMORC_PREFIX')`, `{prefix}-*` names). |
| `CLIMORC_AWS_DEFAULT_PROFILE` | AWS CLI profile; injected as-is for admin subprocesses. Empty = default credential chain. |
| `CLIMORC_GCP_PROJECT` | GCP project for `image build` (empty falls back to the active `gcloud config`). Cluster deploy takes its project from the cluster's `clusters.yaml` entry (or `gcp.project`). |
| `CLIMORC_AWS_DEFAULT_REGION` | AWS region for commands not tied to a cluster; defaults to the default AWS cluster's. |

## Secrets (not in the repo)

Long-lived secrets are fetched at runtime from cloud secret managers and are
**never** stored in the tree:

- **GitHub deploy keys** (CESM mods repos) — AWS Secrets Manager + GCP Secret
  Manager; the cluster nodes are granted read access. See the "Deploy Key Setup"
  sections in [aws/README.md](../aws/README.md) / [gcp/README.md](../gcp/README.md).
  Only the secret *names* are configuration (`cesm_mods.secret` and each
  `cesm_mods.aliases.<name>.secret` in `clusters.yaml`) — see
  [cesm-mods.md](cesm-mods.md).
- **Telemetry needs none.** The collectors authenticate as the cluster's nodes
  (GCP service account, AWS instance role); see [observability.md](observability.md).


## Whose config is it — climorc's, or yours?

The question to ask of any setting: **would it be identical for a different application
on the same cluster?**

| | Examples | Ships in |
| --- | --- | --- |
| **climorc's** — true of the cluster | Slurm timeouts, partition topology, node ceilings, machine capabilities | the tool |
| **yours** — true of your model | compiler flags, MPI affinity, CESM machine/batch XML | your config repo |

Slurm does not care what you run, so `ResumeTimeout` is climorc's. `I_MPI_PIN_DOMAIN` is
Intel-MPI-specific and its values came from tuning one CESM case on one machine type, so
it is yours.

climorc ships a **working** set of CESM CIME templates, so this repo runs your clusters
with no config repo at all. To override them, drop your own beside your `clusters.yaml`:

```
your-config-repo/
  clusters.yaml
  cesm-configs/
    config_machines.xml.j2
    config_compilers.xml.j2
    config_batch.xml.j2
```

`climorc <cloud> cluster configure` picks the directory up automatically when it exists
and passes it to the Ansible role; absent, the bundled templates are used. Note this
resolves *differently* from the registry: `clusters.yaml` never falls back (a
misconfigured `CLIMORC_HOME` should be an error, not somebody else's clusters), whereas
CESM templates always do.

The templates receive `cluster_partitions` — the cluster's partitions with the core
count, ISA and RDMA flag of each — so an override still gets per-partition rendering for
free.


## Fresh-org checklist

To stand up `climorc` for a new organization:

1. **A config root** — `climorc gcp init --prefix <org> --project <project>` and/or
   `climorc aws init --prefix <org> --profile <profile> --region <region>` for
   `~/.config/climorc` (they also check credentials and the state bucket), or `climorc init ./<org>-climorc --repo ...` for a shared
   config repository ([config-repo.md](config-repo.md)). This writes `.env` (every
   knob, commented), `.env.local` (secrets, mode 600) and `clusters.yaml` with your
   `prefix` and project.
2. **Clusters** — `climorc clusters discover --save` for clusters that already run,
   or `climorc clusters zones <region>` and `climorc clusters add --zone <zone> --write`
   for new ones.
3. **`.env`** — set your AWS profile / service-account vars as needed (this is the
   single home for the admin knobs the CLI injects into ansible/gcluster/packer).
4. **`bucket-sync.yaml`** — only if you use `climorc bucket-sync`; create it in your
   config root, one job per cluster bucket (the job shape is shown in
   [new-deployment.md](new-deployment.md#3c-drain-the-new-clusters-output-into-the-sink)).
5. **Hand-applied Terraform roots** (bucket-sync, per-cluster budgets, workstations) —
   copy them into your config repo and add your `terraform.tfvars` and backend
   ([config-repo.md](config-repo.md#terraform-you-apply-by-hand)).
6. **Secrets** — store your GitHub deploy key(s) in the cloud secret managers.

Then follow the from-zero quickstart in the [README](../README.md) and the
per-cloud guides.

## GCP Ansible connection settings

A GCP cluster entry may set `ansible_vars`, a mapping forwarded to the normal
playbook. For example:

```yaml
ansible_vars:
  ansible_user: verified_oslogin_username
  ansible_ssh_private_key_file: /home/operator/.ssh/google_compute_engine
  climorc_gcloud_executable: /opt/google-cloud-sdk/bin/gcloud
```

The IAP proxy derives project and zone from the selected cluster, including after
a zone change. An explicit `ansible_ssh_common_args` overrides the generated proxy;
keep any embedded project/zone current yourself. Omit these options to retain the
existing connection defaults. Use the operator's verified OS Login identity and
key path; these settings neither register keys nor grant access. Never store
credential values or private-key contents in `ansible_vars`: values are passed as
command arguments. Per-cluster `cesm_mods` configuration remains supported.

## GCP reusable deployment options

See [setup and reuse](isolated-gcp-recipe.md) for `dedicated_identity`, exact `image`,
optional IAM/API management, component selection, and builder identity/network
arguments. Existing defaults remain unchanged.

## Optional C4D partition

The `multi-c4d` shape adds C4D to the existing multi-family deployment. See
[C4D wiring, retention, and safe deployment](c4d-partition.md). Existing shapes
are unchanged; adopting C4D on a live cluster requires state/plan review.

