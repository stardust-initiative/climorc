"""Terraform roots that are not clusters, rendered into the workspace like clusters are.

A handful of roots sit beside the cluster ones: the bucket-sync transfer jobs, the cluster
budgets, the GCP workstation scaffolding and the one-time AWS account bootstrap. Their
``.tf`` files ship with climorc and their inputs (``terraform.tfvars``, sometimes a
``backend.hcl``) belong to the operator. They used to be applied in place, with
``terraform -chdir=<climorc>/bucket-sync``, which put the operator's inputs and a
``.terraform/`` directory inside climorc's own tree -- for an installed climorc, inside
``site-packages``.

Now each one is rendered on demand into ``<workspace>/roots/<path>``:

* climorc's ``.tf`` files are linked in, and so is every directory a ``source = "../.."``
  reaches. The layout under ``roots/`` mirrors climorc's tree, so those relative sources
  resolve exactly as they do in a checkout.
* The operator's inputs are linked in from ``<config root>/terraform/<name>/``.
* Values climorc already knows are written to ``climorc.auto.tfvars`` (bucket-sync's
  registry path, a cluster's name and project).

A few roots are templates applied once per cluster or per region: the per-cluster cost
root ``<cloud>/cost-monitoring/deployments/cluster`` becomes ``<cloud>-cost-<alias>`` for
every cluster in clusters.yaml, and the ParallelCluster API root
``aws/terraform/pcluster-api/region`` becomes ``aws-pcluster-api-<region>`` for every
region an AWS cluster is in. Each renders into its own directory with its own state
location (written to ``climorc.backend.hcl``).

Every root here has a remote backend, so nothing authoritative lives in the workspace
and deleting it costs a re-render, as for clusters. A root without one would keep its
state in the disposable workspace, so :func:`render_root` refuses it.

Backward compatibility: inputs are still found where they used to be -- beside the
``.tf`` files in a config repo that vendored them, or in climorc's own tree -- with a
warning naming the new location.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from climorc.config import bucket_sync_file
from climorc.exceptions import ClimorcError
from climorc.utils.console import console
from climorc.utils.paths import located_root, tool_root
from climorc.workspace import tfvars_body, workspace_root

#: The directory in a config root that holds each root's inputs, one subdirectory per root.
INPUTS_DIR = "terraform"

#: Files in an inputs directory that are linked into the rendered root.
_INPUT_PATTERNS = ("terraform.tfvars", "terraform.tfvars.json", "*.auto.tfvars", "*.auto.tfvars.json", "backend.hcl")

#: Written by climorc into the rendered root; never an operator's.
_GENERATED = ("climorc.auto.tfvars", "climorc.backend.hcl")

#: Cost deployment directory that is a per-cluster template, not a root of its own.
CLUSTER_TEMPLATE = "cluster"

#: The ParallelCluster API root: a template rendered once per AWS cluster region.
PCLUSTER_API_TEMPLATE = "aws/terraform/pcluster-api/region"
#: The job-history roots: query tables over the Slurm history in the data buckets.
JOB_HISTORY = {"aws": "aws/terraform/job-history", "gcp": "gcp/terraform/job-history"}

_SOURCE_RE = re.compile(r'^\s*source\s*=\s*"(\.{1,2}/[^"]+)"', re.MULTILINE)
_BACKEND_RE = re.compile(r'^\s*backend\s+"(\w+)"', re.MULTILINE)
#: Top-level ``key =`` assignments in a tfvars file (comments and nested keys excluded).
_TFVAR_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*=", re.MULTILINE)


@dataclass(frozen=True)
class Root:
    """A hand-applied Terraform root: its name and where it lives in climorc's tree.

    A root made from a per-cluster template also carries ``instance`` (the cluster alias:
    its render directory and state prefix). ``auto`` holds values climorc fills from its
    configuration, written only for variables the root declares and the operator's own
    inputs do not set.
    """

    name: str
    path: str
    summary: str
    instance: str | None = None
    state_prefix: str | None = None
    auto: tuple[tuple[str, object], ...] = ()

    @property
    def source(self) -> Path:
        return tool_root() / self.path

    @property
    def render_path(self) -> str:
        """Where under ``<workspace>/roots`` it renders. A template's instances sit beside
        the template, at the same depth, so ``../..`` module sources still resolve."""
        if self.instance is None:
            return self.path
        return str(Path(self.path).parent / self.instance)

    def tf_files(self) -> list[Path]:
        """The root's own ``.tf`` files (not those of directories below it)."""
        return sorted(p for p in self.source.glob("*.tf") if p.is_file())

    def backend(self) -> str | None:
        """The backend type the root declares, or ``None`` when it keeps local state."""
        for tf in self.tf_files():
            match = _BACKEND_RE.search(tf.read_text())
            if match:
                return match.group(1)
        return None

    def declares(self, variable: str) -> bool:
        pattern = re.compile(rf'^\s*variable\s+"{re.escape(variable)}"', re.MULTILINE)
        return any(pattern.search(tf.read_text()) for tf in self.tf_files())


def _fixed() -> tuple[Root, ...]:
    """The roots that are not per cluster, with what climorc can fill in for them.

    Nothing here defaults to a region: bucket-sync's AWS side is the default AWS
    cluster's region and profile, and the workstation scaffolding (Cloud NAT) covers
    every region a GCP cluster is in.
    """
    import climorc.config

    s = climorc.config.settings
    try:
        gcp_regions = tuple(sorted({c["region"] for c in s.gcp.cluster_configs.values() if c.get("region")}))
    except Exception:  # noqa: BLE001 -- no or broken clusters.yaml: nothing to derive
        gcp_regions = ()
    sync = {"aws_region": s.aws.default_region, "aws_profile": s.aws.default_profile, "project_id": s.gcp.project}
    ws = {"project_id": s.gcp.project, "regions": gcp_regions}
    return (
        Root(
            "bucket-sync",
            "bucket-sync",
            "cross-cloud Storage Transfer jobs (from bucket-sync.yaml)",
            auto=tuple((k, v) for k, v in sync.items() if v),
        ),
        Root(
            "gcp-workstations",
            "gcp/terraform/workstations",
            "GCP analysis-workstation scaffolding",
            auto=tuple((k, v) for k, v in ws.items() if v),
        ),
    )


def _cluster_auto(cloud: str, cfg: dict) -> tuple[tuple[str, str], ...]:
    """What a per-cluster root can take from the cluster's config instead of tfvars."""
    pairs = {"cluster": cfg.get("cluster_name")}
    if cloud == "gcp":
        pairs["project_id"] = cfg.get("project")
    else:
        pairs["aws_region"] = cfg.get("region")
        pairs["aws_profile"] = cfg.get("profile")
    return tuple((k, v) for k, v in pairs.items() if v)


def _cluster_configs(cloud: str) -> dict[str, dict]:
    import climorc.config

    try:
        return dict(getattr(climorc.config.settings, cloud).cluster_configs)
    except Exception:  # noqa: BLE001 -- no or broken clusters.yaml: just no per-cluster roots
        return {}


def _pcluster_api_roots() -> list[Root]:
    """One ``aws-pcluster-api-<region>`` per region an AWS cluster is in.

    The API stack is per region and shared by every cluster there, so it is its own
    root rather than part of a cluster's state, which a cluster destroy would take with
    it. climorc fills the region and profile; nothing else needs an input.
    """
    if not (tool_root() / PCLUSTER_API_TEMPLATE / "main.tf").is_file():
        return []
    by_region: dict[str, str | None] = {}
    for cfg in _cluster_configs("aws").values():
        region = cfg.get("region")
        if region and region not in by_region:
            by_region[region] = cfg.get("profile")
    return [
        Root(
            f"aws-pcluster-api-{region}",
            PCLUSTER_API_TEMPLATE,
            f"ParallelCluster API stack in {region}",
            instance=region,
            state_prefix=f"aws/pcluster-api/{region}",
            auto=tuple((k, v) for k, v in {"aws_region": region, "aws_profile": profile}.items() if v),
        )
        for region, profile in sorted(by_region.items())
    ]


def _job_history_roots() -> list[Root]:
    """``aws-job-history`` and ``gcp-job-history``: tables over every cluster's history.

    Each cluster keeps its Slurm accounting data in its data bucket, which outlives it
    (shared/scripts/job_records.py). These roots are long-lived, hold metadata only, and
    list every cluster of the cloud in clusters.yaml, destroyed or not, so a cluster's
    history stays queryable after it is gone. Re-apply after adding a cluster.
    """
    import climorc.config

    found = []
    s = climorc.config.settings
    for cloud, path in JOB_HISTORY.items():
        if not (tool_root() / path / "main.tf").is_file():
            continue
        configs = _cluster_configs(cloud)
        if not configs:
            continue
        if cloud == "aws":
            clusters = {
                c["cluster_name"]: {"bucket": c["s3_bucket"]}
                for c in configs.values()
                if c.get("cluster_name") and c.get("s3_bucket")
            }
            auto = {"aws_region": s.aws.default_region, "aws_profile": s.aws.default_profile, "clusters": clusters}
        else:
            clusters = {
                c["cluster_name"]: {"bucket": c["gcs_bucket"], "region": c["region"]}
                for c in configs.values()
                if c.get("cluster_name") and c.get("gcs_bucket") and c.get("region")
            }
            auto = {"project_id": s.gcp.project, "clusters": clusters}
        found.append(
            Root(
                f"{cloud}-job-history",
                path,
                f"{cloud.upper()} job-history tables over every cluster's data bucket",
                state_prefix=f"{cloud}/job-history",
                auto=tuple((k, v) for k, v in auto.items() if v),
            )
        )
    return found


def roots() -> dict[str, Root]:
    """Every hand-applied root, by name.

    Cost deployments are discovered (``<cloud>/cost-monitoring/deployments/<dir>`` becomes
    ``<cloud>-cost-<dir>``), so adding one to climorc needs no change here. The ``cluster``
    deployment is a template: it becomes ``<cloud>-cost-<alias>`` for each of that cloud's
    clusters in clusters.yaml, never a root of its own.
    """
    found = {r.name: r for r in _fixed()}
    found.update({r.name: r for r in _pcluster_api_roots()})
    found.update({r.name: r for r in _job_history_roots()})
    for cloud in ("aws", "gcp"):
        base = tool_root() / cloud / "cost-monitoring" / "deployments"
        if not base.is_dir():
            continue
        dirs = sorted(p for p in base.iterdir() if (p / "main.tf").is_file())
        for dep in dirs:
            if dep.name == CLUSTER_TEMPLATE:
                continue
            name = f"{cloud}-cost-{dep.name}"
            found[name] = Root(name, f"{cloud}/cost-monitoring/deployments/{dep.name}", f"{cloud.upper()} cost export")
        if not (base / CLUSTER_TEMPLATE / "main.tf").is_file():
            continue
        taken = {d.name for d in dirs}
        for alias, cfg in _cluster_configs(cloud).items():
            name = f"{cloud}-cost-{alias}"
            if name in found or alias in taken:
                continue  # an alias named like a shipped deployment would share its directory
            found[name] = Root(
                name,
                f"{cloud}/cost-monitoring/deployments/{CLUSTER_TEMPLATE}",
                f"budget for {cfg.get('cluster_name', alias)}",
                instance=alias,
                state_prefix=f"{cloud}/cost-monitoring/{alias}",
                auto=_cluster_auto(cloud, cfg),
            )
    return found


def get_root(name: str) -> Root:
    known = roots()
    if name not in known:
        raise ClimorcError(f"no Terraform root named '{name}'. Known: {', '.join(known)}")
    return known[name]


def inputs_dir(root: Root) -> Path | None:
    """The operator's directory for this root's inputs, if a config root exists."""
    config = located_root()
    return config / INPUTS_DIR / root.name if config else None


def _input_files(directory: Path) -> list[Path]:
    files: dict[str, Path] = {}
    for pattern in _INPUT_PATTERNS:
        for path in directory.glob(pattern):
            if path.is_file():
                files[path.name] = path
    return sorted(files.values())


def _legacy_dirs(root: Root) -> list[Path]:
    """Where inputs lived before ``terraform/<name>/``, newest convention first."""
    if root.instance is not None:
        # Per-cluster roots are new: there is no older location, and the template's own
        # directory is shared by every cluster, so inputs found there would apply to all.
        return []
    candidates = []
    config = located_root()
    if config:
        candidates.append(config / root.path)  # a config repo that vendored the .tf files
    candidates.append(root.source)  # a single climorc checkout
    return list(dict.fromkeys(candidates))


def find_inputs(root: Root) -> tuple[Path | None, list[Path]]:
    """The directory holding this root's inputs and the files to link from it.

    ``terraform/<name>/`` in the config root wins when it exists, even empty: creating it
    is how an operator says "this is where my inputs are now", and an older copy left
    elsewhere must not override it.
    """
    current = inputs_dir(root)
    if current and current.is_dir():
        return current, _input_files(current)
    for legacy in _legacy_dirs(root):
        files = _input_files(legacy)
        if files:
            return legacy, files
    return None, []


def _clear(dest: Path) -> None:
    """Drop what the last render put here, keeping Terraform's own working files."""
    for path in dest.iterdir():
        if path.is_symlink() or path.name in _GENERATED:
            path.unlink()


def _link_sources(root: Root, dest: Path, roots_dir: Path) -> None:
    """Link every directory a relative ``source`` reaches, at its mirrored position."""
    tree = tool_root().resolve()
    for tf in root.tf_files():
        for rel in _SOURCE_RE.findall(tf.read_text()):
            target = (root.source / rel).resolve()
            try:
                mirrored = roots_dir / target.relative_to(tree)
            except ValueError as e:
                raise ClimorcError(f"{tf.name} in '{root.name}' sources {rel}, outside climorc's tree") from e
            if mirrored.is_symlink() or not mirrored.exists():
                mirrored.parent.mkdir(parents=True, exist_ok=True)
                if mirrored.is_symlink():
                    mirrored.unlink()
                mirrored.symlink_to(target)


def render_root(name: str) -> Path:
    """Write a hand-applied root into the workspace and return its directory."""
    root = get_root(name)
    if not root.source.is_dir():
        raise ClimorcError(f"climorc ships no '{root.path}' (looked in {root.source})")
    if root.backend() is None:
        # Its state would land in the workspace, which is a cache: deleting it would
        # orphan every resource the root created.
        raise ClimorcError(f"'{root.name}' declares no remote backend; climorc tf will not keep its state in a cache")

    roots_dir = workspace_root() / "roots"
    dest = roots_dir / root.render_path
    dest.mkdir(parents=True, exist_ok=True)
    _clear(dest)

    for tf in root.tf_files():
        (dest / tf.name).symlink_to(tf)
    _link_sources(root, dest, roots_dir)

    where, files = find_inputs(root)
    for path in files:
        (dest / path.name).symlink_to(path.resolve())
    if where is not None and where != inputs_dir(root):
        new_home = inputs_dir(root) or f"<config root>/{INPUTS_DIR}/{root.name}"
        names = ", ".join(p.name for p in files)
        console.print(
            f"[yellow]'{root.name}' read its inputs from {where}, an older location. "
            f"Move {names} to {new_home}.[/yellow]"
        )

    # *.auto.tfvars load after terraform.tfvars, so a derived value would silently beat
    # the operator's own: write only what their inputs leave unset.
    given = {m.group(1) for path in files for m in _TFVAR_KEY_RE.finditer(path.read_text())}
    auto: dict = {k: v for k, v in root.auto if root.declares(k) and k not in given}
    if root.declares("bucket_sync_file"):
        registry = bucket_sync_file()
        if registry:
            auto["bucket_sync_file"] = str(registry.resolve())
    if auto:
        (dest / "climorc.auto.tfvars").write_text(
            "# Written by climorc from your configuration. Edits are overwritten.\n" + tfvars_body(auto)
        )
    if root.state_prefix:
        # gcs takes a prefix (a folder); s3 takes the object's key.
        if root.backend() == "s3":
            assignment = f'key = "{root.state_prefix}/terraform.tfstate"'
        else:
            assignment = f'prefix = "{root.state_prefix}"'
        (dest / "climorc.backend.hcl").write_text(
            f"# Written by climorc: this root's own state location. Edits are overwritten.\n{assignment}\n"
        )

    return dest
