# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.8.0] - 2026-12-30

### Added

- **Every resource is labelled with its cluster and component.** AWS: the cluster
  root's `default_tags` add `Cluster` to everything it creates (VPC, NAT gateway,
  addresses, FSx, the accounting database, buckets, log groups, keys...), and each
  module adds a `Component`; the other roots, Packer images and their snapshots are
  tagged too. GCP: `default_labels` add `cluster`, and every nodeset and the Lustre
  instance carry `cluster`, `component`, `environment`, `project` and `managed-by`.
  A GCP controller keeps the labels it has, because a label change replaces a
  running controller; the Toolkit's `ghpc_deployment` names its cluster. The scheme
  and where each label comes from: `docs/cost.md#labels`. Existing clusters get the
  labels at their next deploy, in place (on GCP the compute node templates are
  replaced, which affects only nodes created after).

### Changed

- **CI no longer depends on Ansible Galaxy being up.** If Galaxy fails, the Ansible
  jobs take the same collections from the `ansible` package on PyPI, and either way
  every collection is checked against its range in `requirements.yml` (#31).

## [0.7.1] - 2026-12-29

### Changed

- **Cost documentation.** `docs/cost.md` (was `docs/native-cost-guide.md`) explains how
  a job's cost and a cluster's cost are worked out: the formulas, where the rates come
  from on each cloud, worked examples of a requeued job and of a cluster's fixed
  resources, what each estimate leaves out, which resources carry the cluster
  tag/label, how to read the bill against the estimate, and Athena and BigQuery
  queries that price the job history.

## [0.7.0] - 2026-12-24

### Added

- **Job history kept for good.** Every cluster's complete Slurm accounting data (every
  job, attempt and step, and the node events) goes to its data bucket under
  `slurm/cluster=<cluster>/`, which outlives the cluster. `climorc-job-records` writes
  it on its 5-minute run; `--flush` uploads whatever the bucket lacks (also the
  backfill).
- **Query tables** over that history in two long-lived roots: `aws-job-history` (Glue
  and Athena) and `gcp-job-history` (BigQuery), each with `jobs`, `job_attempts` and
  `node_events`, covering every cluster in clusters.yaml.
- Job records carry `job_key` (`<cluster>/<job id>/<first submit UTC>`), unique even
  after a cluster is recreated; the `end` record carries `case`.

### Changed

- **`cluster-teardown-check` fails until the job history is in the bucket** (it runs
  the flush first). A cluster without the new writer cannot pass: run `cluster
  configure <alias>` first.
- A requeued job gets one `end` record per attempt, so per-job cost counts every
  attempt it was billed for.
- `climorc clusters add` writes `accounting: true` for a new AWS cluster
  (`--no-accounting` to leave it out): ~$15 a month while it exists, nothing after.
  Existing entries are not changed.
- Job-record times are UTC on every controller.

### Fixed

- Redeploying a destroyed AWS dev cluster failed with `BucketAlreadyOwnedByYou`: the
  bucket check before apply asked AWS without the cluster's profile (it read only
  `AWS_PROFILE`, which climorc does not set), found nothing, and apply tried to create
  the kept bucket. It now falls back to the deployment's `aws_profile`.

## [0.6.0] - 2026-12-23

### Added

- **GCP images: build, test, promote.** `climorc gcp image build` publishes to
  `<family>-test`, which dev clusters now boot by default; `climorc gcp image promote`
  copies a tested image into `<family>`, which prod clusters boot. Prod instance
  templates follow their family, so a build used to reach prod's next node untested.
  An explicit `image_family:` on an entry still wins. **Upgrading:** a dev cluster with
  no `image_family:` needs an image in the test family (build one) before its next
  deploy.
- **A first AWS cluster in a new region is guided.** `climorc aws image copy --to-region`
  copies the CESM AMI (AMIs are regional; `clusters add` then picks it up), and
  `climorc aws deploy-key replicate --to-region` replicates the cesm_mods deploy keys with
  Secrets Manager's own replication. `climorc aws init --region` checks both and prints
  the command, and the create-cluster skill leads them.
- **The ParallelCluster API is a Terraform root.** `aws-pcluster-api-<region>`, one per
  region with an AWS cluster in clusters.yaml, creates the region's API stack (same
  ParallelCluster version as the clusters and the AMI) with its
  own state, so no cluster's destroy can take it away. It grants the API the IAM access
  ParallelCluster needs to create a cluster's roles (AWS's scoped policy, plus attaching
  climorc's `cesm-*` policies and tagging `cesm-*` alarms); eu-north-1's hand-made stack
  had an inline policy over every role instead. `climorc aws init` points at it
  instead of a hand-run CloudFormation command. A stack created by hand can be imported
  (aws/terraform/cesm-hpc/README.md).

### Changed

- **AWS clusters have no SSH key unless their entry names one.** Access is SSM, so a
  new cluster gets no EC2 key pair and needs no public key on the operator's machine.
  ParallelCluster cannot remove a running cluster's key: **an existing cluster created
  with one must pin it**, `key_name: <prefix>-cesm-parallelcluster` (the old default),
  before its next deploy, or the deploy fails.
- **GCP nodes no longer update their own packages.** The image masks Rocky's
  `dnf-makecache` and `dnf-automatic` timers, which ran on compute nodes in the middle
  of jobs, with `apply_updates = yes`. Every node now runs exactly the packages of its
  image, so security fixes arrive only with a rebuilt image and a redeploy. Takes effect
  on clusters deployed from an image built with this release.

### Fixed

- **A new AWS cluster comes up.** Three faults failed every new AWS cluster's create
  (existing ones predate them): the ParallelCluster API could not create the cluster's
  IAM roles or tag its alarms (now granted by `aws-pcluster-api-<region>`); and
  `setup_cesm.sh`, which AWS runs as `ubuntu`, aborted on a root-owned copy of itself
  after a verified checkout. The S3 convenience mount (`~/cesm-output`) also never
  mounted on AWS: the IAM-role lookup did not use IMDSv2. Syncing was unaffected; it
  uses the AWS CLI.
- **AWS starts like GCP when the CESM checkout is incomplete.** `init_cesm.sh` leaves the
  `CESM_INSTALL_FAILED` sentinel and exits 0 on both clouds. On AWS it exited 1, which
  rolled back the whole cluster and deleted the logs that said why.
- **A new AWS cluster deploys on our AMI without overrides.** Compute nodes defaulted to
  a 50 GB root volume, smaller than the AMI's 100 GB, which ParallelCluster rejects; only
  clusters that set `compute_root_volume_size` in `tfvars` could deploy. The default is
  now 100 GB.
- **AWS clusters outside the state bucket's region can deploy.** The S3 backend took
  the cluster's region, and S3 answers a request to the wrong region with a 301, so
  `terraform init` failed for any cluster outside the bucket's region. Init now passes
  the bucket's region: the default AWS cluster's, or `CLIMORC_TF_STATE_REGION`.
- **sackd no longer fails in a loop on GCP nodes.** The image enabled `sackd`, which is
  for login nodes only, on every node. Without a `--conf-server` it timed out and
  restarted every ~90 s for the life of each node, about two-thirds of the syslog that
  compute nodes shipped to Cloud Logging. slurm-gcp still enables it on login nodes.
  Also takes effect only with a rebuilt image.
- **A run's last progress and error lines reach the cloud.** The moment the model ends,
  `case.run` gzips every run-directory log and deletes the plain file, so lines written
  after the collector's last poll (the final model day; for a short run, all of it; a
  crash's last error lines) were never shipped. The collector now also reads each
  finished `.gz` in full: coupler logs in the run directory and the archive, and a
  failed run's component logs. Those lines arrive twice (`log.file.name` ending in
  `.gz` the second time); see docs/observability.md for how to count them. Progress
  volume doubles, to about 30 MB per 100 simulated years.
- **A resubmitted run's progress is no longer skipped.** Two runs of one case share their
  first ~6 KB, and the collector told files apart by their first 1 KB, so a new run of a
  case looked already read. It now uses 16 KiB.

- **Coupler memory reaches the cloud's logs.** CESM prints its memory highwater as
  `-0.00 MB` on our images, which the collector's pattern did not accept, so every
  `cesm_progress` memory line shipped without `model_date`, `highwater_mb` or `usage_mb`,
  on both clouds. Use `usage_mb` where the highwater is zero. Run `cluster configure` to
  pick up the fix.

## [0.5.1] - 2026-12-17

### Fixed

- **The collector's first run on a cluster with history no longer floods the log.**
  It read every CESM log on `/shared` from the beginning, and CloudWatch refuses
  entries over 14 days old. The exporter counts that as a failure of the whole batch and
  retries it, so the entries CloudWatch had accepted were written again on every try
  (each line about 13 times on a cluster with months of runs), and the collector's
  journal filled with errors. File receivers now skip files untouched for 7 days,
  and every logs pipeline drops records older than 13 days before export, on both
  clouds. Duplicates already written age out with the group's 30-day retention.

## [0.5.0] - 2026-12-16

### Changed

- **Observability is native to each cloud; ClickHouse is gone.** The controller's
  OpenTelemetry collector now ships into the cloud the cluster runs on, as the node
  (no keys, no secret): Cloud Logging + Managed Service for Prometheus on GCP,
  CloudWatch Logs + Amazon Managed Prometheus on AWS. climorc emits the signals and
  documents them ([docs/observability.md](docs/observability.md)); it no longer ships
  a monitoring stack. Syslog, Slurm daemon logs and GCP host metrics are left to the
  cloud's own agent (Ops Agent, ParallelCluster CloudWatch) instead of being shipped twice.
- Every signal carries `cluster` = the cluster's billing label/tag value (new
  `cluster_label` group var), so telemetry, job records and spend join on it.
- Raw CESM run logs are no longer shipped (they are on Lustre and in the object store),
  and build logs only as the lines that explain a failure (~700 KB of compile commands
  per build before).
  Error signatures from live run directories are emitted instead, one event per signature
  per file per minute with a count. A collector restart no longer re-reads its files.
- **A run is visible while it runs, and after its cluster is lost.** The coupler's
  per-model-day progress and memory lines are shipped from the live run directory
  (`cesm_progress`), and every Slurm job gets a `start` record (case, compset, grid,
  run length, nodes, instance type) as well as its `end` record.
- Per-job cost is a **job record**: one JSON line per finished Slurm job (`instance_type`,
  `node_seconds`, `user`, `state`, …) written from `sacct` by `climorc-job-records`
  (cron, installed by the new `job-records` role, so no hand install), shipped to the
  cloud's logs and kept 400 days. No price is stored; price on read.
- The per-cluster cost root (`<cloud>-cost-<alias>`) is the native budget alone.

### Added

- Terraform `observability` module on both clouds, applied with the cluster: an AMP
  workspace, `/climorc/<cluster>/{cesm,jobs}` log groups and the head node's policy (AWS);
  a 400-day log bucket + sink for job records (GCP).

### Removed

- `climorc observe` and `climorc cost`, the `CLIMORC_OBSERVE_*` / `CLIMORC_COST_*`
  settings, the `{aws,gcp}-secrets` roles and `clickhouse-credentials`, the ClickHouse
  dashboards and query guide (`observability/`), the per-job stores
  (`<cloud>-cost-account` / `-project` roots, `slurm-jobs` modules), the Slurm cost
  epilog and `instance_prices.csv`. The ClickHouse stack is preserved at
  [v0.4.0](https://github.com/stardust-initiative/climorc/tree/v0.4.0/observability).
- The compute-node collector init (`otelcol-compute-init`, `/shared/.otelcol-env`): no
  image ever carried a collector, so it never ran. `/shared/.otelcol-env` held the
  ClickHouse password world-readable on Lustre; `cluster configure` deletes it.
- The GCP image's Ops Agent `cesm.yaml` (every node re-shipped the same /shared files).
- A hand-installed v0.4.0 cost epilog (`EpilogSlurmctld=…cost_epilog.sh`,
  `/usr/local/sbin/cost_epilog.sh`, `/etc/default/cost-epilog`): `cluster configure`
  takes it out of slurm.conf, reconfigures Slurm and deletes it.

### Fixed

- **AWS: every CESM build failed after `cluster configure`.** The rendered
  `config_compilers.xml` put GCP's Intel MPI library directories first on the link
  line. A ParallelCluster image has Intel MPI too, so OpenMPI's `mpif90` linked Intel's
  `libmpi.so.12` and the link failed (`undefined reference to symbol 'ompi_mpi_byte'`).
  The MPI directories are now `cime_mpi_lib_dirs`: Intel MPI on GCP (unchanged), EFA on
  AWS, as AWS's hand-written file had. Re-run `climorc aws cluster configure` on any
  AWS cluster configured with any earlier release (0.1.0 on). A case created after such a
  configure keeps the bad flags in its own `Macros.*` files, which `case.setup --reset`
  and a clean build do not replace: re-create the case.
- The CESM 2.2.0 install runs in the background and is polled: a first install (~10 min)
  outlived an AWS SSM session and `cluster configure` failed as `UNREACHABLE`.
- `climorc aws cluster {deploy,configure,destroy}` checked credentials with the default
  chain, which drops `AWS_PROFILE`, so on a machine with only a named profile they
  stopped at the check. They now use `CLIMORC_AWS_DEFAULT_PROFILE`, as Terraform and
  Ansible already did; with none set, the default chain is unchanged.

### Upgrading

- Run `climorc <cloud> cluster deploy <alias>` (new Terraform: AWS workspace, log groups
  and head-node policy; GCP job-record bucket), then `cluster configure <alias>`.
- If you applied the per-job stores (`<cloud>-cost-account` / `-project`), export what you
  want from `job_costs` and destroy them **before** upgrading: climorc no longer ships them.
- Delete the `clickhouse-credentials` secrets; nothing reads them.
- AWS job records need Slurm accounting (`accounting: true`).

## [0.4.0] - 2026-12-16

### Added

- `naming: zonal` (top level of clusters.yaml): every per-cluster name carries the zone.
  The data bucket is `{prefix}-model-data-<code><zone-letter>[-dev]` on both clouds, the
  GCP VPC and Lustre `cesm-vpc-…` / `cesm-lustre-…` likewise, and the AWS project name
  (the prefix of its IAM, security group and GuardDuty names) `cesm-hpc-…`. A zone holds
  one prod and one dev cluster, and two zones of one region can each hold a pair.
  `climorc gcp|aws init` and the first `clusters add` of an empty registry write it.
- `climorc clusters pin-names [--write]` moves an existing registry to zonal names: it pins
  each cluster's current bucket, VPC, Lustre or AWS project name (only those that would
  change) and sets `naming: zonal`, so nothing that exists is renamed.
- `climorc clusters zones <region>`: per zone, the HPC families offered, what climorc can
  build from them (and which offered families no blueprint wires), and whether its prod
  and dev slots are free or which cluster already holds each.
- Docs: what prod and dev clusters are for (prod runs jobs; dev is where images,
  partitions and cluster changes are tried first), in docs/CONFIGURATION.md.

### Changed

- **Breaking:** `clusters add` takes `--zone` (required); `--region` is gone. An HPC
  cluster lives in one zone, so the zone is the choice; `clusters zones` lists them. The
  `create-cluster` skill now shows the zones and asks the user to pick one.
- `clusters add` checks every derived name (cluster, bucket, VPC, Terraform state,
  Lustre, AWS project) against the registry's clusters and names the clash. Before, it
  compared only the cluster name, so it proposed a cluster in a second zone of a region
  that would have reused the first one's bucket.
- A registry without `naming:` is `naming: regional`, the names climorc derived before,
  so it renders exactly as it did.

## [0.3.0] - 2026-12-16

### Added

- A bucket-sync job may name its own `dest_bucket`; the top-level one is the default.
  The Terraform grants the transfer service access to each extra destination.
- `start_hour` in bucket-sync.yaml (default 2, UTC), the hour every job's schedule starts.
- `climorc bucket-sync init` and `climorc bucket-sync job add/remove`, which write
  bucket-sync.yaml so nobody has to learn its keys. `job add <alias>` fills the source
  bucket, cloud and destination prefix from the cluster.

### Changed

- A bucket-sync job's `minute` is optional: jobs without one start 10 minutes apart, in
  job-name order. Explicit minutes are kept, so existing schedules do not move.
- Unknown keys in a bucket-sync job are an error instead of being ignored.
- The bucket-sync Terraform no longer falls back to `bucket-sync.yaml.example`.

- **Breaking (AWS):** `partitions:` replaces the fixed queue set, in the same form as
  GCP's: a list of instance types, or a mapping with `default`, `max_nodes`, and (to pin
  an existing cluster's names) `type` and `compute_resource`. One Slurm queue each,
  the default first; `nodes:` and `max_nodes` apply per queue. `compute: <type>` is now
  shorthand for a one-queue `partitions: [<type>]`, with no hidden extra queues. To keep
  a running cluster's queues exactly (as 0.2.0 built them), write
  `production: {type: <compute>, compute_resource: hpc, default: true}`,
  `hpc7a-48xl: {type: hpc7a.48xlarge, max_nodes: 50}` and
  `hpc6a-48xl: {type: hpc6a.48xlarge, max_nodes: 50}`; the ParallelCluster config is then
  byte-identical. The Terraform inputs `compute_instance_type`, `fallback_queues`,
  `compute_min_count` and `compute_max_count` are replaced by `compute_queues`.
- `climorc clusters add --cloud aws` writes one partition per instance family the zone
  offers (its largest size), and `clusters discover` writes a running cluster's queues.

- AWS keys for what used to be `tfvars:`: `image` (the AMI; `clusters add` writes the
  newest CESM AMI), `controller` (head node), `lustre_size` (FSx; also on GCP, as
  `lustre_size_gib`), `accounting` (the Slurm accounting DB), and `secrets` (extra
  Secrets Manager names).
- AWS `pcluster_role_arn` is optional: Terraform reads the API stack's
  `ParallelClusterApiUserRole` output.
- AWS `secret_names` is derived: the `cesm_mods` deploy keys, `clickhouse-credentials`,
  then `secrets:`.
- A second AWS cluster in the same account (profile) and region reuses the first one's
  key pair, Session Manager document, KMS key and log group, and GuardDuty, and reads
  input from and stages transfers through its bucket. Each cluster after the first in
  an account gets its own workstation role, `ParallelClusterS3Access-<ident>`.
- `climorc clusters remove <alias>` and `climorc clusters default <alias>`.
- `climorc clusters add` flags: `--dev`, `--partitions`, `--nodes`, `--controller`,
  `--lustre-size`, `--default`.
- Commands that edit clusters.yaml or bucket-sync.yaml keep the file's comments
  (new dependency: ruamel.yaml).

- `climorc gcp init` and `climorc aws init`: write the prefix and the project or profile
  into clusters.yaml (creating the config root if needed), then check, read-only, the
  credentials, the `<prefix>-tfstate` state bucket and (AWS) the ParallelCluster API
  stack, printing the command that creates whatever is missing.
- `climorc clusters add --region <region>` picks the zone that offers the best partition
  set climorc can build, skipping zones that already have a cluster of that tier. The
  alias is optional (`<code><zone-letter>[-dev]`), `--cloud` follows from the zone or
  region name, and a cluster name already in the registry is refused.
- A `create-cluster` skill (`.claude/skills/`) that leads an agent through init, add and
  deploy from "create a cluster in <region>".
- **Breaking (AWS):** one naming rule on both clouds: `cesm-<code><zone-letter>[-dev]`.
  AWS prod clusters were `cesm-<code><zone-letter>-prod`; an existing one must pin
  `cluster_name:` (its state key is unchanged). `clusters discover` uses the same alias
  rule and pins any name off it.

### Fixed

- `climorc clusters add --cloud aws` ignored the configured AWS profile, so it found no
  credentials on a machine with named profiles.

### Removed

- `machines.AWS_QUEUES`: the queues are each cluster's own.
- `retired_clusters` and `climorc clusters retired`. Retirement history belongs in your
  own docs; a sync job's source is any bucket and does not need a cluster record. A
  leftover `retired_clusters:` block is ignored; delete it.
- The test asserting every cluster bucket has a sync job: sync is explicit.

## [0.2.0] - 2026-12-14

### Removed

- Terraform allowlists: the AWS region list (claimed hpc6a support) and the GCP h4d
  region list; GCP's unused `compute_machine_type` variable and its own type list.
  They were checked-in inventory, and they went stale (#239).
- The dead settings `CLIMORC_AWS_TASKS_PER_NODE`, `CLIMORC_GCP_H3_TASKS_PER_NODE` and
  `CLIMORC_GCP_C2D_TASKS_PER_NODE`. Nothing read them, and the c2d value (112) was the
  vCPU count, not the 56 cores (#223).

- The `moved.tf` state-migration blocks: `{aws,gcp}/terraform/cesm-hpc/extras/moved.tf` and
  `modules/cluster/moved.tf`. They moved resources from a pre-module layout that only
  one organisation's state ever had. **Before upgrading, remove `extra_files: [moved.tf]`
  from `clusters.yaml`**; naming a missing extra file is an error. If you have state
  from before the `module.cluster` refactor, apply with the previous release first.

- `gcp/terraform/cesm-hpc/configs/config_batch_{euw4,usc1}.xml`, and the per-region
  `config_batch_<code>.xml` name GCP clusters derived. GCP renders its CIME batch XML from
  the cluster's partitions, so these files were only read by the role's verbatim-copy
  path, which no derived cluster takes. An entry that wants that path names its own file
  with `config_batch:`.

- `CLIMORC_GCP_GCS_BUCKET` (`settings.gcp.gcs_bucket`): nothing read it. Each cluster's
  bucket comes from `clusters.yaml`.

- The example deployment directories (`{aws,gcp}/terraform/cesm-hpc/deployments/*`) and
  Ansible inventories (`{aws,gcp}/ansible/inventories/*`). Nothing read them at runtime:
  every cluster is rendered from `clusters.yaml`. They were the test suite's golden
  copies, named after one organisation's regions. Tests now render a fictional
  registry (`tests/data/clusters-fixture.yaml`) and compare it with a snapshot
  (`tests/snapshots/`), and CI validates rendered roots instead. A `clusters.yaml`
  entry that sets `deployment_dir`/`ansible_inventory` to one of the removed paths
  must point at a copy in the config root (`climorc clusters render` produces one).

### Changed

- Docs, help text and code comments use placeholders (`<alias>`, `<zone>`,
  `<region>`, `<cluster>`) instead of one organisation's clusters and regions.
  Zone-specific findings are stated as the general rule plus how to check it
  (`climorc gcp partitions list -z <zone>`). Per-family core counts point to
  `climorc/machines.py` instead of restating them. The AWS cesm-hpc README and
  ARCHITECTURE now describe the climorc flow, not hand-run Terraform against
  committed deployment directories.

- The gcluster blueprint templates (`multi.yaml`, `h4d.yaml`) no longer hold a
  region, zone, machine type, disk type or controller type: each is `(rendered)`,
  filled from `clusters.yaml` and `climorc/machines.py`, and a value left unrendered
  stops the render. Their comments no longer name zones or clusters. Rendered
  blueprints are unchanged.

- **Breaking:** `clusters.yaml.example` and `bucket-sync.yaml.example` are placeholder
  templates (`<zone>`, `<alias>`, ...), and climorc **never loads them**. Before, a
  checkout with no registry silently ran against the example's clusters, which were
  one organisation's real fleet. Now no registry means no clusters, and the error
  points at `climorc init` / `clusters add` / `clusters discover`. Keep your
  registries in your config root, or point `CLIMORC_CLUSTERS_FILE` /
  `CLIMORC_BUCKET_SYNC_FILE` at them.
- `climorc clusters discover` reads each running AWS cluster's compute type from
  its ParallelCluster config, so discovered entries are complete.
- The test suite runs against fictional registries (`tests/data/`). A filled-in
  copy of each example is checked to load and render.

- **Breaking:** an AWS cluster must name its `compute:` instance type. The default
  (`hpc7a.96xlarge`) is gone: which type to run is a capacity and cost choice. A type
  not in `climorc/machines.py` must also set `tasks_per_node:`; climorc no longer
  guesses 192.
- `climorc/machines.py` is the only place instance types are defined. The AWS
  template's two fallback queues are now rendered from `AWS_QUEUES` (the
  `fallback_queues` input; the ParallelCluster config is byte-identical). The cost
  partition map is derived from the same table, and AWS `production` resolves per
  cluster.
- The Slurm cost epilog has no built-in partition map, so an unmapped partition
  prices as `unknown`. `climorc cost epilog-env --cluster <name>` prints the
  `/etc/default/cost-epilog` lines, including COST_PARTITION_INSTANCE. **Add it to
  any controller running the epilog**, or new jobs price as `unknown`.

- Templates and scripts no longer default to a region. Each value is now required or
  derived from where it runs:
  - Terraform `region`/`zone`/`aws_region`/`compute_availability_zone` are required;
    climorc renders them.
  - The Packer `aws_region` and `zone` are required; `climorc … image build` passes them.
  - `deploy.sh` needs REGION/ZONE from env or tfvars.
  - bucket-sync's `aws_region` and the workstations' `regions` are filled by
    `climorc tf` from clusters.yaml. An operator's own tfvars still win; the derived
    value is written only for keys they leave unset.
  - Node scripts (`init_cesm.sh`, `apply-cesm-mods`, the observability e2e scripts)
    read the region from instance metadata (IMDSv2), and the e2e scripts require the
    cluster name.
  - The account bootstrap takes `aws_region` (the Identity Center region) instead of
    pinning `us-east-1`.

- No setting defaults to a particular region. The AWS default region, the GCP default
  zone, a workstation's default bucket and its service account are read from
  `clusters.yaml`. The region and zone come from the default cluster. The service
  account is that of a cluster in the workstation's region, else the default
  cluster's, as Terraform names it. They used to be hardcoded (`eu-north-1`,
  `europe-west4-b`, `{prefix}-model-data-usc1`, `cesm-analysis-ws-euw4b`/`-usc1b`).
  The `CLIMORC_*` variables still override them. With no registry, `--region`/`--zone`
  become required instead of silently defaulting. `climorc clusters discover` also
  honours `AWS_REGION`/`AWS_DEFAULT_REGION`.

- Per-cluster cost roots come from clusters.yaml. climorc used to ship one directory per
  cluster for two specific clusters (`aws-cost-eun1b-prod`, `gcp-cost-euw4b-prod`), with
  state prefixes fixed in their `backend.tf`. Now `{aws,gcp}/cost-monitoring/deployments/cluster`
  is a template, and `climorc tf list` shows one `<cloud>-cost-<alias>` root per cluster.
  Each renders into its own directory with its own state prefix
  (`<cloud>/cost-monitoring/<alias>`), and climorc fills in the cluster's name and project
  or region. The old root names are gone: rename `terraform/<old name>/` input
  directories to `terraform/<cloud>-cost-<alias>/`. State at the old prefixes is not
  migrated, so move it first if you ever applied one.

### Fixed

- The AWS Slurm accounting database could only be created in eu-north-1: its second-AZ
  subnet defaulted to `eu-north-1a` and nothing overrode it. It is now the region's
  first standard AZ other than the cluster's private subnet (`db_subnet_az` still
  overrides).

- `climorc doctor` checks that Application Default Credentials can read the Terraform
  state bucket. Fresh ADC for the wrong Google account used to pass doctor, then fail
  `terraform init` with a 403 that did not name the account.
- The gcloud login check runs in climorc's configured GCP project. It used to probe
  gcloud's active project, so it passed when that project was an unrelated one, and it
  required a gcloud default project even when climorc had one configured.
- GCP image: the Packer cleanup step empties `/etc/hostname`, so nodes no longer boot
  under the build VM's `packer-<uuid>` name and race the guest agent's rename. A node
  that lost that race failed slurm-gcp setup and was `NODE_FAIL`ed after 30 minutes
  (#4). Takes effect with the next image build.
- Long-running commands (Terraform, gcluster, Packer, Ansible) keep the machine awake
  while they run: `systemd-inhibit` on Linux, `caffeinate` on macOS, and nothing where
  neither is available or allowed. Closing a laptop lid still suspends it.
  `CLIMORC_NO_INHIBIT=1` turns this off.
- Ansible no longer hangs on a dead connection. Its SSH now sends keepalives
  (`ServerAliveInterval=30`, `ServerAliveCountMax=6`), so a silently dropped connection
  or IAP tunnel fails the host as UNREACHABLE within about 3 minutes. The two GCP
  `dnf install <url>` tasks have a network timeout and a 15-minute cap.
- Every GCP child process (gcloud, Terraform, gcluster, Ansible, google-auth) now targets
  the cluster's own project through `CLOUDSDK_CORE_PROJECT`, `GOOGLE_CLOUD_PROJECT`,
  `GOOGLE_CLOUD_QUOTA_PROJECT` and `CLIMORC_GCP_PROJECT`, instead of falling back to
  gcloud's active project. They are set per process, so gcloud's config is never
  changed and parallel commands for different projects stay apart. `doctor` notes
  when gcloud's own default differs.
- `docs/gcp-e2e-test.md`: build the QPC6 real-compset test on stock CAM (`restore-cam`),
  not with the mods applied. Mods that add physics or chemistry may not compile under
  stock QPC6.

## [0.1.3] - 2026-12-09

### Fixed

- An installed climorc can configure a cluster. `cluster deploy` and `cluster configure`
  reported success while the Ansible layer had configured nothing, for three reasons:
  - The Ansible collections the playbooks need (`google.cloud` for the GCP inventory,
    `amazon.aws` for AWS, and others) were never installed outside CI. `configure` now
    installs any that are missing into `~/.ansible/collections`. Their
    `requirements.yml` now ships in the wheel.
  - `google-auth` and `requests`, which the GCP inventory plugin imports, were
    development-only dependencies. They are now runtime dependencies.
  - Ansible treats an inventory it cannot parse as a warning, and a play that matches
    no host exits 0. climorc now sets `ANSIBLE_INVENTORY_UNPARSED_FAILED` and limits
    the playbook to the group it targets (`controller` on GCP, `head_node` on AWS), so
    either case fails the command.
  - On GCP, Ansible's plain `ssh` never offered `~/.ssh/google_compute_engine`, the
    key OS Login knows. `configure` worked only while an SSH agent held that key, and
    for an account that had never run `gcloud compute ssh` it hung for its 30-minute
    connection timeout. `configure` now creates the key if needed, registers it with
    OS Login (`gcloud compute os-login ssh-keys add`), and passes it as
    `--private-key`. A key file set in an inventory still takes precedence.
- `climorc doctor` checks the Ansible collections, and `--fix` installs them. The
  `ansible` check is now required on both clouds; it was optional and GCP-only, left
  over from when Ansible was a development dependency.

## [0.1.2] - 2026-12-09

### Added

- `climorc tf list|render|init|plan|apply|destroy <root>` for the Terraform roots that
  are not clusters (`bucket-sync`, the `*-cost-*` roots, `gcp-workstations`). Each is rendered into the workspace like a cluster root, with inputs
  read from `terraform/<root>/` in the config root, so applying one no longer writes
  `terraform.tfvars` or `.terraform/` into climorc's own tree (or `site-packages`).
  These roots now ship in the wheel.
- Terraform runs share one provider cache (`TF_PLUGIN_CACHE_DIR`, default
  `<workspace>/.terraform-plugins`) instead of downloading providers into every root.
  An existing `TF_PLUGIN_CACHE_DIR` wins.

### Changed

- AWS SSH host entries go to `~/.ssh/climorc_config`, as GCP's already did, instead of
  into `~/.ssh/config`. Entries an older climorc wrote into `~/.ssh/config` are moved
  there on the next write, so every existing `ssh <alias>` keeps working; entries you
  wrote yourself are never touched.
- `~/.ssh/climorc_config` keeps one block per host. GCP used to rewrite it with only
  the latest host, so connecting to one workstation dropped the entry for another.

- [docs/aws-account-bootstrap.md](docs/aws-account-bootstrap.md) documents the one-time
  AWS account setup (`aws/terraform/bootstrap-account-access.tf`): what it grants, how
  to scope the CI role, and how to keep its local state.

### Fixed

- The `github_actions_sub` example for the AWS account bootstrap was `my-org:/my-repo:*`,
  which no GitHub token matches (the subject is `repo:<org>/<repo>:<context>`).

### Deprecated

- Inputs for those roots beside their `.tf` files (in climorc's tree, or in a config
  repo that vendored them). They are still read, with a warning naming
  `terraform/<root>/`.

## [0.1.1] - 2026-12-03

### Added

- `climorc init [DIR] [--repo]` — creates a config root: `~/.config/climorc` by
  default, or a config repository with a `pyproject.toml` that pins climorc.
  `.env.example` now ships in the wheel so an installed climorc can write it.
- [docs/config-repo.md](docs/config-repo.md) — keeping configuration in a home folder
  or a shared config repository; pinning, upgrading, hand-applied Terraform roots.

### Fixed

- GCP commands used gcloud's active project even when climorc was configured with one
  (`gcp.project` in clusters.yaml or `CLIMORC_GCP_PROJECT`), so `climorc gcp cesm
  status` could report no instances for a running cluster. The configured project now
  wins; gcloud's is the fallback.
- `~/.config/climorc` was searched for config files but not treated as the config
  root: `doctor` reported its files missing, `cesm-configs/` and relative
  `deployment_dir`s there were ignored, and `clusters add --write` with no config
  anywhere wrote into climorc's own install directory. It is now a full config root,
  and commands that write config never target climorc's tree.
- `clusters discover --save` writes to the config root in use (a repo you are in),
  falling back to `~/.config/climorc`.
- `doctor` checks for the placeholder `myorg` prefix even without a `.env` (the prefix
  can come from `clusters.yaml`).

## [0.1.0] - 2026-12-03

First public release. climorc grew out of an internal tool that ran CESM production
workloads on AWS and GCP; this release is that tool with every organization-specific
value moved into user configuration. Issue numbers such as `#208` in code comments
refer to that pre-release tracker.

### Added

- `climorc {aws,gcp} cluster` — cluster lifecycle (deploy, configure, status, destroy)
  on AWS ParallelCluster and GCP Cluster Toolkit, with a teardown preflight that refuses
  to destroy a cluster with active jobs or unsynced output.
- `climorc clusters` — a single `clusters.yaml` registry from which climorc renders each
  cluster's Terraform root, gcluster blueprint and Ansible inventory (`list`, `show`,
  `render`, `add`, `discover`, `retired`).
- `climorc {aws,gcp} cesm` — connect to clusters (SSM / IAP), case status, task-count
  suggestions, data upload and download.
- `climorc {aws,gcp} ws` — analysis workstations with object-store mounts.
- `climorc {aws,gcp} image` — Packer image builds; `climorc {aws,gcp} deploy-key` for
  private CESM mods repositories.
- `climorc bucket-sync`, `climorc cost` and `climorc observe` — cross-cloud output
  consolidation, per-job cost attribution, and the ClickHouse + Grafana observability
  stack.
- `climorc doctor` — local environment preflight with `--fix`.
- Ansible configuration layer for CESM 2.1.5 and 2.2.0 side by side, cluster helper
  scripts (`apply-cesm-mods`, `sync-cesm-data`, …), and vendored slurm-gcp patches.
