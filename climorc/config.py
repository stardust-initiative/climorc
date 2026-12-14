"""Centralized configuration using pydantic-settings.

Reads from .env file at repo root and environment variables.
Env vars use CLIMORC_ prefix + section prefix (AWS_, GCP_, PATH_).
"""

import os
from pathlib import Path

import yaml
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from climorc import machines, registry
from climorc.exceptions import ClimorcError
from climorc.utils.paths import config_search_path, writable_root


def _find_config(name: str) -> Path | None:
    """Locate a user-config file.

    Looks in the project root (``$CLIMORC_HOME``, else the nearest ancestor of the
    current directory holding a config marker) and then in the climorc tree, so a
    single checkout that is both tool and config still works. Anchoring on the
    *invocation context* rather than on ``__file__`` is what lets the config live
    in its own repository.
    """
    for root in config_search_path():
        candidate = root / name
        if candidate.is_file():
            return candidate
    return None


_env_file = _find_config(".env")
# `.env.local` beside `.env` layers over it (pydantic-settings: later files win). It is
# where secrets go when `.env` itself is tracked in a config repo -- e.g. an API key
# for `climorc observe` -- so the shared file stays secret-free.
_env_local = (_env_file.parent if _env_file else writable_root()) / ".env.local"
_env_file_cfg = {
    "env_file": (_env_file or ".env", _env_local),
    "env_file_encoding": "utf-8",
    "extra": "ignore",
    # Let the `prefix` field be set by its name too (not only its CLIMORC_PREFIX
    # alias), so tests/callers can pass prefix=... directly.
    "populate_by_name": True,
}


#: Default org-naming prefix. A deliberate placeholder: object-store bucket names
#: are globally unique, so forgetting to set ``CLIMORC_PREFIX`` fails safely (a
#: nonexistent ``myorg-*`` bucket) rather than colliding with real data. Set
#: ``CLIMORC_PREFIX=<your-org>`` in a local (gitignored) ``.env``. This only
#: replaces org-specific ``{prefix}-*`` names; the many generic ``cesm-*`` names
#: (the model, e.g. ``cesm-euw4b``) are not org-specific and stay.
_PREFIX_DEFAULT = "myorg"


def _registry_default(*path, fallback=""):
    """A default read from ``clusters.yaml`` itself (``prefix``, ``gcp.project``, ...).

    The registry is the one file an operator has to write, so org identity is allowed
    to live in it. Environment variables still win — these are only defaults — which
    keeps ``.env`` a pure override layer rather than a second required file.
    """
    node = _CLUSTERS
    for key in path:
        node = (node or {}).get(key) if isinstance(node, dict) else None
    return node or fallback


def _prefix_field():
    """A per-settings ``prefix`` field bound to the *shared* ``CLIMORC_PREFIX`` env
    var, so one prefix drives every ``{prefix}-*`` name across AWS/GCP/sync while
    still respecting each instance's ``.env`` / ``_env_file`` like any other field
    (the alias overrides the class's ``CLIMORC_<SECTION>_`` env prefix)."""
    return Field(
        default_factory=lambda: _registry_default("prefix", fallback=_PREFIX_DEFAULT), validation_alias="CLIMORC_PREFIX"
    )


# -----------------------------------------------------------------------------
# Deployment registry — the clusters/regions/buckets a user actually has.
# -----------------------------------------------------------------------------
# This is user-owned topology, NOT something to hardcode in an org-agnostic tool,
# so it lives in an external YAML: ``clusters.yaml`` (gitignored), with
# ``clusters.yaml.example`` shipped as the template. Resolution order:
# ``$CLIMORC_CLUSTERS_FILE`` → ``clusters.yaml`` → ``clusters.yaml.example``
# (so a fresh checkout works out of the box, and ``cp clusters.yaml.example
# clusters.yaml`` lets you edit your own). Bucket values may contain the
# ``{prefix}`` template, resolved against CLIMORC_PREFIX per settings instance.
# The bucket-sync topology lives in a sibling ``bucket-sync.yaml`` (see below).
def _load_clusters() -> dict:
    override = os.environ.get("CLIMORC_CLUSTERS_FILE")
    path = Path(override) if override else (_find_config("clusters.yaml") or _find_config("clusters.yaml.example"))
    if not path or not path.is_file():
        return {}
    return yaml.safe_load(path.read_text()) or {}


_CLUSTERS = _load_clusters()


def _resolve_prefix(cfg: dict, prefix: str) -> dict:
    """Format any ``{prefix}`` template in a cluster entry's string values."""
    return {k: (v.format(prefix=prefix) if isinstance(v, str) and "{prefix}" in v else v) for k, v in cfg.items()}


def _cloud_clusters(cloud: str) -> dict:
    entries = (_CLUSTERS.get(cloud) or {}).get("clusters") or {}
    retired = (_CLUSTERS.get(cloud) or {}).get("retired_clusters") or {}
    if isinstance(retired, dict) and entries.keys() & retired.keys():
        raise ClimorcError(f"{cloud}: an alias cannot be both active and retired.")
    return entries


def retired_clusters(cloud: str) -> dict:
    """Historical inventory only; never part of active deployment lookup."""
    if cloud not in ("gcp", "aws"):
        raise ClimorcError(f"Unknown cloud '{cloud}'.")
    records = (_CLUSTERS.get(cloud) or {}).get("retired_clusters") or {}
    if not isinstance(records, dict):
        raise ClimorcError(f"{cloud}.retired_clusters must be a mapping.")
    overlap = records.keys() & _cloud_clusters(cloud).keys()
    if overlap:
        raise ClimorcError(f"Cluster aliases cannot be both active and retired: {', '.join(sorted(overlap))}")
    for alias, record in records.items():
        if not isinstance(record, dict) or not record.get("cluster_name"):
            raise ClimorcError(f"Retired cluster '{alias}' needs a cluster_name.")
    return records


def _cloud_default_cluster(cloud: str) -> str:
    """The cloud's ``default_cluster`` from the registry, or ``""`` if unset.

    The value may be a registry alias or a full ``cluster_name`` — see
    :func:`_find_cluster`. There is deliberately no built-in fallback: a default
    alias is one organisation's topology, so hardcoding one would both reintroduce
    the org coupling the registry exists to remove and turn a missing registry into
    a confusing "unknown cluster" error instead of "no registry".
    """
    return (_CLUSTERS.get(cloud) or {}).get("default_cluster") or ""


def _known(configs: dict) -> str:
    return ", ".join(f"{alias} ({cfg.get('cluster_name')})" for alias, cfg in configs.items())


def _find_cluster(configs: dict, wanted: str) -> dict:
    """Look a cluster up by its registry alias *or* its full ``cluster_name``.

    The alias is deliberately not derivable from the deployed name (``euw4`` vs
    ``cesm-euw4b``), so accepting both means neither `--cluster` nor the registry's
    ``default`` forces the reader to remember which spelling a given context wants.
    """
    if not configs:
        raise ClimorcError(
            "No clusters are configured. Copy clusters.yaml.example to clusters.yaml in "
            "your config directory, or point climorc at it with CLIMORC_HOME=<dir> "
            "(or CLIMORC_CLUSTERS_FILE=<file>)."
        )
    if not wanted:
        raise ClimorcError(
            "No cluster given and the registry sets no 'default_cluster'. Pass --cluster, "
            f"or set default_cluster in clusters.yaml. Available: {_known(configs)}."
        )
    if wanted in configs:
        return configs[wanted]
    for cfg in configs.values():
        if cfg.get("cluster_name") == wanted:
            return cfg
    raise ClimorcError(f"Unknown cluster '{wanted}'. Available (alias (cluster_name)): {_known(configs)}")


def _default_cluster_value(settings, key: str) -> str:
    """``key`` of the registry's default cluster for a cloud, or ``""``.

    Region/zone/bucket defaults are read from the registry rather than hardcoded: a
    built-in default would be one organisation's region. A registry that names no
    default cluster but holds exactly one uses that one. Anything else (no registry,
    an ambiguous one, an entry that does not normalise) yields ``""``, and the
    command that needs the value asks for it.
    """
    try:
        configs = settings.cluster_configs
        wanted = settings.default_cluster or (next(iter(configs)) if len(configs) == 1 else "")
        return str(_find_cluster(configs, wanted).get(key) or "") if wanted else ""
    except Exception:  # a broken registry must not stop climorc importing
        return ""


def _cloud_image_family(cloud: str, fallback: str) -> str:
    return (_CLUSTERS.get(cloud) or {}).get("image_family") or fallback


# -----------------------------------------------------------------------------
# Bucket-sync registry — which cluster outputs sync to the central sink.
# -----------------------------------------------------------------------------
# Same story as the cluster registry: user-owned topology in an external YAML,
# ``bucket-sync.yaml`` (gitignored) / ``bucket-sync.yaml.example``, resolution
# ``$CLIMORC_BUCKET_SYNC_FILE`` → ``bucket-sync.yaml`` → ``bucket-sync.yaml.example``.
# This same file also drives the bucket-sync Terraform (``bucket-sync/main.tf``
# yamldecodes it), so the job definitions live in exactly one place. Transfer
# jobs are given stable custom names (``transferJobs/{prefix}-{alias}``) by the
# Terraform, so the CLI derives the job name from the alias — no post-apply IDs.
def bucket_sync_file() -> Path | None:
    """The resolved bucket-sync registry, or ``None`` if there is none.

    Exposed because the bucket-sync Terraform needs the same answer the CLI reached:
    the root ships with climorc, the registry belongs to the user, and only a
    single-checkout install has them in one directory.
    """
    override = os.environ.get("CLIMORC_BUCKET_SYNC_FILE")
    if override:
        return Path(override)
    return _find_config("bucket-sync.yaml") or _find_config("bucket-sync.yaml.example")


def _load_bucket_sync() -> dict:
    path = bucket_sync_file()
    if not path or not path.is_file():
        return {}
    return yaml.safe_load(path.read_text()) or {}


_BUCKET_SYNC = _load_bucket_sync()


class AWSSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLIMORC_AWS_", **_env_file_cfg)

    prefix: str = _prefix_field()
    # Region of the registry's default AWS cluster (see _default_cluster_value);
    # CLIMORC_AWS_DEFAULT_REGION overrides. Empty when the registry cannot say.
    default_region: str | None = None
    # AWS CLI profile (org-specific). Empty = default credential chain; consumers
    # omit --profile when unset. Set via CLIMORC_AWS_DEFAULT_PROFILE.
    default_profile: str = Field(default_factory=lambda: _registry_default("aws", "profile"))
    default_ssh_user: str = "ubuntu"
    # {prefix}-* names default to None and are composed from `prefix` below, so a
    # per-name override (e.g. CLIMORC_AWS_S3_BUCKET) still wins.
    default_key_name: str | None = None
    ws_instance_type: str = "t3.xlarge"
    ws_tag_key: str = "Domain"
    ws_tag_value: str = "Workstation"
    ws_ebs_volume_size: int = 500
    iam_instance_profile: str = "ParallelClusterS3Access"
    s3_bucket: str | None = None
    # Bucket mounted by default on a new workstation: the default cluster's. Workstations
    # are analysis boxes, not tied to a cluster; mount others on demand via
    # `climorc aws ws mount`. Override with CLIMORC_AWS_WS_DEFAULT_BUCKET.
    ws_default_bucket: str | None = None
    tasks_per_node: int = 192
    default_cluster: str = _cloud_default_cluster("aws")

    @model_validator(mode="after")
    def _compose_prefixed_names(self) -> "AWSSettings":
        """Fill any {prefix}-* name not explicitly set from the org prefix."""
        if self.default_key_name is None:
            self.default_key_name = f"{self.prefix}-cesm-parallelcluster"
        if self.s3_bucket is None:
            self.s3_bucket = f"{self.prefix}-cesm-data"
        if self.default_region is None:
            self.default_region = _default_cluster_value(self, "region")
        if self.ws_default_bucket is None:
            self.ws_default_bucket = _default_cluster_value(self, "s3_bucket")
        return self

    @property
    def cluster_configs(self) -> dict:
        """AWS clusters from the registry, expanded and with {prefix} resolved."""
        return {
            alias: registry.normalize_aws(
                alias,
                _resolve_prefix(cfg, self.prefix),
                prefix=self.prefix,
                profile=self.default_profile,
                cesm_mods=_CLUSTERS.get("cesm_mods"),
            )
            for alias, cfg in _cloud_clusters("aws").items()
        }

    @property
    def default_cluster_name(self) -> str:
        """cluster_name of the default cluster (from the registry)."""
        return self.get_cluster_config()["cluster_name"]

    def get_cluster_config(self, alias: str | None = None) -> dict:
        """Config for a cluster alias or full cluster_name. Defaults to `default`."""
        return _find_cluster(self.cluster_configs, alias or self.default_cluster)


class GCPSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLIMORC_GCP_", **_env_file_cfg)

    prefix: str = _prefix_field()
    # GCP project every GCP command works in (get_gcp_project_id()). Defaults to
    # `gcp.project` in clusters.yaml; CLIMORC_GCP_PROJECT overrides it. Empty falls
    # back to the active `gcloud config` project.
    # NB: cluster deploy/destroy do NOT use this — they take the project from the
    # deployment's terraform.tfvars, the same source `terraform apply` reads.
    project: str = Field(default_factory=lambda: _registry_default("gcp", "project"))
    # Zone of the registry's default GCP cluster (see _default_cluster_value);
    # CLIMORC_GCP_DEFAULT_ZONE overrides. Empty when the registry cannot say.
    default_zone: str | None = None
    default_machine_type: str = "n2-standard-32"
    default_boot_disk_size: int = 2000
    # Compute service account (account-specific — no default; set via
    # CLIMORC_GCP_DEFAULT_SERVICE_ACCOUNT, e.g. "<PROJECT_NUMBER>-compute@developer.gserviceaccount.com").
    default_service_account: str = ""
    # Analysis-workstation service-account account IDs (not full emails), by region.
    # A workstation launches as the least-privilege SA a cluster's deployment created
    # (the GCP iam Terraform module), so climorc can reach the controller over IAP
    # with no copied credentials; the email is "{id}@{project_id}.iam.gserviceaccount.com".
    # Normally empty: ws_service_account_for_zone() derives the ID from the registry.
    # CLIMORC_GCP_WS_SERVICE_ACCOUNTS (JSON, region -> ID) and
    # CLIMORC_GCP_WS_SERVICE_ACCOUNT_ID (one ID for every region) override it.
    ws_service_accounts: dict[str, str] = {}
    ws_service_account_id: str = ""
    default_ssh_user: str = "ubuntu"
    ws_boot_disk_size: str = "100GB"
    # GCP image family: what `climorc gcp image build` publishes to, what `image list`
    # queries, and what every cluster's controller and compute nodes boot from unless
    # the cluster names its own (#238). Sourced from the registry (`gcp.image_family`
    # in clusters.yaml) like default_cluster, with a code fallback;
    # CLIMORC_GCP_IMAGE_FAMILY still overrides.
    image_family: str = _cloud_image_family("gcp", registry.DEFAULT_GCP_IMAGE_FAMILY)
    # Bucket mounted by default on a new workstation: the default cluster's. Workstations
    # are analysis boxes, not tied to a cluster; mount others on demand via
    # `climorc gcp ws mount`. Override with CLIMORC_GCP_WS_DEFAULT_BUCKET.
    ws_default_bucket: str | None = None
    h3_tasks_per_node: int = 88
    c2d_tasks_per_node: int = 112
    default_cluster: str = _cloud_default_cluster("gcp")

    @model_validator(mode="after")
    def _compose_prefixed_names(self) -> "GCPSettings":
        """Fill any {prefix}-* name not explicitly set from the org prefix."""
        if self.default_zone is None:
            self.default_zone = _default_cluster_value(self, "zone")
        if self.ws_default_bucket is None:
            self.ws_default_bucket = _default_cluster_value(self, "gcs_bucket")
        return self

    @property
    def cluster_configs(self) -> dict:
        """GCP clusters from the registry, expanded and with {prefix} resolved."""
        return {
            alias: registry.normalize_gcp(
                alias,
                _resolve_prefix(cfg, self.prefix),
                prefix=self.prefix,
                project=self.project,
                image_family=self.image_family,
                cesm_mods=_CLUSTERS.get("cesm_mods"),
            )
            for alias, cfg in _cloud_clusters("gcp").items()
        }

    def get_cluster_config(self, alias: str | None = None) -> dict:
        """Config for a cluster alias or full cluster_name. Defaults to `default`."""
        return _find_cluster(self.cluster_configs, alias or self.default_cluster)

    def ws_service_account_for_zone(self, zone: str) -> str:
        """Workstation SA account ID for a launch zone.

        The SA is a project-level resource each cluster deployment creates, so a
        workstation in any zone of a region uses that region's cluster's SA, and the
        default cluster's SA serves a region with no cluster (workstations need not
        share a cluster's zone). Within a region the default cluster wins, then one in
        the same zone, then prod over dev: the deployment most likely to outlive the
        workstation.
        """
        from climorc.workspace import gcp_tfvars

        region = zone.rsplit("-", 1)[0]
        if region in self.ws_service_accounts:
            return self.ws_service_accounts[region]
        if self.ws_service_account_id:
            return self.ws_service_account_id

        def sa_of(cfg: dict) -> str:
            try:
                return gcp_tfvars(cfg)["workstation_service_account_name"]
            except KeyError:  # an explicit-schema entry: Terraform inputs not derivable
                return ""

        configs = self.cluster_configs
        ranked = sorted(
            (c for c in configs.values() if c.get("region") == region),
            key=lambda c: (c.get("alias") != self.default_cluster, c.get("zone") != zone, bool(c.get("dev"))),
        )
        default = configs.get(self.default_cluster)
        for cfg in [*ranked, *([default] if default else [])]:
            if sa := sa_of(cfg):
                return sa
        raise ClimorcError(
            f"No workstation service account for {zone}: no cluster in clusters.yaml provides one. "
            "Set CLIMORC_GCP_WS_SERVICE_ACCOUNT_ID, or deploy a cluster in the project first."
        )


class CesmSettings(BaseSettings):
    """CESM-side inputs that belong to the org rather than to a cluster.

    These reach the cluster through Ansible (``cesm-common`` writes them into
    ``/etc/profile.d``), because the scripts that consume them run there, not here.

    DEPRECATED: the mods settings below moved to ``cesm_mods:`` in clusters.yaml
    (top level, overridable per cluster). They are still honoured, with a warning,
    for a cluster whose registry declares no ``cesm_mods`` at all; see
    :func:`climorc.utils.run.cesm_mods_env`. Remove after one release.
    """

    model_config = SettingsConfigDict(env_prefix="CLIMORC_CESM_", **_env_file_cfg)

    # GitHub org base for the default mods repo, e.g. "git@github.com:acme".
    # apply-cesm-mods composes "<org>/cesm-mods.git" from it. Empty (the default)
    # means the cluster gets no default repo and apply-cesm-mods requires an
    # explicit -r/CESM_MODS_REPO — correct for an org with no mods repo.
    mods_gh_org: str = ""
    # Full git URL, when the repo is not "<org>/cesm-mods.git". Wins over mods_gh_org.
    mods_repo: str = ""
    # Deploy-key secret name (AWS Secrets Manager / GCP Secret Manager) for the
    # DEFAULT repo above. Reaches the cluster as CESM_MODS_DEFAULT_SECRET — not
    # CESM_MODS_SECRET, which stays the user's explicit override — so it never
    # shadows an alias's own key. Empty: apply-cesm-mods' built-in fallback.
    mods_secret: str = ""
    # Repo aliases for `apply-cesm-mods -r <name>`: entries "name=url[#secret]",
    # separated by spaces and/or commas, e.g.
    #   "extra=git@github.com:acme/extra-mods.git#extra-deploy-key"
    # The secret is optional; without it the alias follows the default precedence.
    mods_aliases: str = ""


class TerraformSettings(BaseSettings):
    """Backend inputs the CLI hands to ``terraform init``.

    Terraform backend blocks cannot interpolate variables, so the tracked
    ``backend.tf`` carries only deployment identity (state key/prefix, region) and
    the org-specific state bucket is supplied at init time as
    ``-backend-config=bucket=…``. One bucket serves every root, so this is a single
    setting composed from the shared prefix rather than a file per root.
    """

    model_config = SettingsConfigDict(env_prefix="CLIMORC_TF_", **_env_file_cfg)

    prefix: str = _prefix_field()
    # Composed from `prefix` below; CLIMORC_TF_STATE_BUCKET overrides it for orgs
    # whose state bucket does not follow the {prefix}-tfstate convention.
    state_bucket: str | None = None

    @model_validator(mode="after")
    def _compose_prefixed_names(self) -> "TerraformSettings":
        """Fill the state bucket from the org prefix unless explicitly set."""
        if self.state_bucket is None:
            self.state_bucket = f"{self.prefix}-tfstate"
        return self


class PathSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLIMORC_PATH_", **_env_file_cfg)

    ws_upload_dir: str = "ws-uploads"
    ws_output_dir: str = "model-data"
    cesm_install_path: str = "/shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts"
    shared_cesm_dir: str = "/shared/cesm"


class SyncSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLIMORC_SYNC_", **_env_file_cfg)

    prefix: str = _prefix_field()
    # GCP project that runs the transfer jobs. Empty falls back to the
    # ``project`` in bucket-sync.yaml; CLIMORC_SYNC_GCP_PROJECT still overrides.
    gcp_project: str = ""

    @model_validator(mode="after")
    def _default_project_from_registry(self) -> "SyncSettings":
        if not self.gcp_project:
            self.gcp_project = _BUCKET_SYNC.get("project", "")
        return self

    @property
    def sync_jobs(self) -> dict:
        """Sync jobs from the bucket-sync registry, with {prefix} resolved.

        The transfer jobs carry stable custom names (assigned by the bucket-sync
        Terraform as ``transferJobs/{prefix}-{alias}``), so the reference the CLI
        needs is derived from the alias — no GCP-assigned IDs are stored here.
        """
        dest = _BUCKET_SYNC.get("dest_bucket", "").replace("{prefix}", self.prefix)
        jobs = {}
        for alias, job in (_BUCKET_SYNC.get("jobs") or {}).items():
            src = job.get("source_bucket", "").replace("{prefix}", self.prefix)
            cloud = str(job.get("cloud", "")).upper()
            jobs[alias] = {
                "job_name": f"transferJobs/{self.prefix}-{alias}",
                "description": f"{cloud} {src} → GCS {dest}/{job.get('dest_prefix', '')}",
            }
        return jobs

    def get_sync_job(self, alias: str) -> dict:
        """Get config for a sync job alias."""
        if not self.sync_jobs:
            raise ValueError(
                "No sync jobs are configured. Copy bucket-sync.yaml.example to bucket-sync.yaml "
                "in your config directory, or point climorc at it with CLIMORC_HOME=<dir> "
                "(or CLIMORC_BUCKET_SYNC_FILE=<file>)."
            )
        if alias not in self.sync_jobs:
            available = ", ".join(self.sync_jobs.keys())
            raise ValueError(f"Unknown sync job '{alias}'. Available: {available}")
        return self.sync_jobs[alias]


def _aws_cluster_configs() -> dict:
    """Expanded AWS cluster configs, without importing settings at module scope."""
    return settings.aws.cluster_configs


def _gcp_cluster_configs() -> dict:
    """Expanded GCP cluster configs."""
    return settings.gcp.cluster_configs


class CostSettings(BaseSettings):
    """Cost backfill config — cluster aliases + Slurm partition→instance maps.

    Production cost is native (BigQuery/Athena + the Slurm epilog); this only
    configures `climorc cost backfill`. The GCP target defaults to
    <gcp_project>:<gcp_cost_dataset>.job_costs and is overridable per invocation.
    """

    model_config = SettingsConfigDict(env_prefix="CLIMORC_COST_", **_env_file_cfg)

    # GCP project holding the cost dataset (account-specific — no default; set via
    # CLIMORC_COST_GCP_PROJECT). The GCP backfill target is overridable per invocation.
    gcp_project: str = ""
    gcp_cost_dataset: str = "cost_monitoring"
    # Historical billing aliases not in the deployment registry — renamed clusters
    # whose old billing rows still carry the old name. Empty by default: such a
    # name is org data, not a tool default, and a default would show a cluster
    # that does not exist in every fresh org's `climorc cost list`.
    #
    # Set CLIMORC_COST_HISTORICAL_CLUSTERS to JSON to retain your own, e.g.
    #   {"old-name": {"cloud": "aws", "region": "eu-north-1"}}
    historical_clusters: dict[str, dict] = {}

    @property
    def clusters(self) -> dict:
        """cluster_name -> {cloud, region} for every cluster in the deployment
        registry (used to validate the `cluster` billing tag and drive
        dashboards), plus any retained historical aliases."""
        # Read the EXPANDED configs, not the raw registry entries. `cluster_name` and
        # `region` are derived, so a short-form entry (`{zone: ..., partitions: ...}`)
        # does not spell either -- and every real registry is short-form. Reading the
        # raw entry made `climorc cost list` raise KeyError('region') against any
        # derived cluster; it only looked fine because the suite pinned itself to a
        # clusters.yaml.example still written in the legacy explicit schema.
        out = dict(self.historical_clusters)
        for cloud, configs in (("aws", _aws_cluster_configs()), ("gcp", _gcp_cluster_configs())):
            for cfg in configs.values():
                out[cfg["cluster_name"]] = {"cloud": cloud, "region": cfg["region"]}
        return out

    @property
    def partition_instance_types(self) -> dict:
        """Slurm partition -> instance type, per cloud. Used to price a job from
        its `sacct` partition. The AWS cluster template defines three queues, not
        one; a partition missing here prices as `unknown` (#112). Mirrored by
        `instance_for_partition` in shared/cost-monitoring/adapters/slurm/cost_epilog.sh
        -- keep the two in step."""
        return {
            # Derived from the capability table rather than restated, so the queue list
            # cannot disagree with the one CIME renders from (#228).
            "aws": {q: (t or registry.DEFAULT_AWS_COMPUTE_INSTANCE_TYPE) for q, t in machines.AWS_QUEUES.items()},
            "gcp": {
                "h4d": "h4d-standard-192",
                "h3": "h3-standard-88",
                "c2d": "c2d-highcpu-112",
            },
        }


class ObserveSettings(BaseSettings):
    """ClickHouse Cloud control-plane API — used by `climorc observe` to start/stop
    the shared ClickHouse service so it only bills compute while a long job is
    being observed or someone is actively debugging in Grafana.

    A *stopped* service (unlike an *idle* one) is NOT woken by the always-on OTel
    collectors' inserts, so stopping it is a hard $0-compute cutoff that needs no
    node-side config changes.

    Credentials are the ClickHouse Cloud **organization API key** (key id +
    secret) — NOT the data-plane CLICKHOUSE_* vars the collectors/`climorc cost`
    use. They and the org/service UUIDs are read from the repo-root .env
    (CLIMORC_OBSERVE_* vars). The API key is a secret and has no default.
    """

    model_config = SettingsConfigDict(env_prefix="CLIMORC_OBSERVE_", **_env_file_cfg)

    clickhouse_api_url: str = "https://api.clickhouse.cloud/v1"
    clickhouse_org_id: str = ""
    clickhouse_service_id: str = ""
    clickhouse_api_key_id: str = ""
    clickhouse_api_key_secret: str = ""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    aws: AWSSettings = AWSSettings()
    gcp: GCPSettings = GCPSettings()
    cesm: CesmSettings = CesmSettings()
    terraform: TerraformSettings = TerraformSettings()
    paths: PathSettings = PathSettings()
    sync: SyncSettings = SyncSettings()
    cost: CostSettings = CostSettings()
    observe: ObserveSettings = ObserveSettings()


settings = Settings()
