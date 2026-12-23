"""The cluster registry: what an operator writes, and what climorc derives from it.

A cluster entry is meant to be a handful of lines. Everything that follows from a
convention — names, buckets, backend keys, Slurm labels, task counts, the Terraform
root and Ansible inventory themselves — is derived here rather than written out by
hand, because hand-written copies of derivable values drift apart (identical
clusters end up with different Lustre names).

Two shapes are accepted:

*minimal* (preferred)
    ``{zone: <zone>, partitions: {h4d: {default: true}}}`` — climorc derives the rest and
    renders the deployment root on demand (see :mod:`climorc.workspace`).

*explicit* (the original schema)
    An entry carrying ``deployment_dir``/``ansible_inventory`` points at directories
    the operator maintains. Those win outright: an org that has customised a root
    beyond what the registry can express keeps driving it, and nothing about the
    upgrade path forces a rewrite.

Both normalise to the same dict, so everything downstream of :mod:`climorc.config`
is indifferent to which was written.
"""

import difflib
import re

from climorc import machines
from climorc.exceptions import ClimorcError

#: Keys whose presence marks an entry as explicit (operator-maintained directories).
EXPLICIT_KEYS = ("deployment_dir", "ansible_inventory")

#: Physical cores per node by GCP partition — what CESM wants for NTASKS, one MPI rank
#: each. Derived from the capability table so the core count, the machine type it comes
#: from, and the CIME machine definition can no longer disagree (#223, #224).
TASKS_PER_NODE = {p: f["cores"] for p, f in machines.GCP_FAMILIES.items()}

#: The GCP machine type each partition is built from, same source.
MACHINE_TYPES = {p: f["machine_type"] for p, f in machines.GCP_FAMILIES.items()}

#: Physical cores per AWS compute instance type. A type not listed in
#: ``machines.AWS_FAMILIES`` needs an explicit ``tasks_per_node``.
AWS_TASKS_PER_NODE = {t: f["cores"] for t, f in machines.AWS_FAMILIES.items()}

#: Compute-node ceilings by environment, mirroring DEFAULT_MAX_NODES on GCP.
DEFAULT_AWS_MAX_NODES = {"prod": 50, "dev": 5}

#: Compute shapes a GCP cluster can take, as blueprint template + partition list.
#: The partition named first is the Slurm default.
GCP_SHAPES = {
    "multi": ("multi.yaml", ("h4d", "h3", "c2d")),
    "h4d": ("h4d.yaml", ("h4d",)),
    "multi-c4d": ("multi.yaml", ("h4d", "h3", "c2d", "c4d")),
}

#: Per-partition node ceilings, by environment. Dev clusters exist to be cheap.
DEFAULT_MAX_NODES = {
    "prod": {"h4d": 50, "h3": 20, "c2d": 20, "c4d": 3},
    "dev": {"h4d": 5, "h3": 5, "c2d": 5, "c4d": 1},
}

DEFAULT_CONTROLLER_MACHINE_TYPE = "c3-standard-8"

#: The Packer bakery's output family (gcp/bakery/cesm-hpc). Rocky 9 / slurm-gcp 6.12
#: images live here; the Rocky 8 `cesm-slurm` family is retired (issue #91).
DEFAULT_GCP_IMAGE_FAMILY = "cesm-slurm-rocky9"
#: Builds land in ``<family>-test`` and dev clusters boot it. Prod clusters boot the
#: family itself, which their instance templates follow (every new node boots its
#: newest image), so an image reaches it only once tested: `climorc gcp image promote`.
GCP_TEST_FAMILY_SUFFIX = "-test"


def gcp_test_family(family: str) -> str:
    return family if family.endswith(GCP_TEST_FAMILY_SUFFIX) else family + GCP_TEST_FAMILY_SUFFIX


#: How a registry derives the names of each cluster's own resources, set by the top-level
#: `naming:` key.
#:
#: zonal     every name carries the zone: bucket {prefix}-model-data-<ident>, GCP VPC
#:           cesm-vpc-<ident> and Lustre cesm-lustre-<ident>, AWS project cesm-hpc-<ident>
#:           (which prefixes its IAM, security groups and GuardDuty). One prod and one
#:           dev cluster per zone. What `climorc gcp|aws init` writes.
#: regional  the names climorc used before 0.4.0: the bucket and VPC carry only the
#:           region, Lustre and the AWS project only the tier. A second cluster of the
#:           same tier in a region collides with the first unless those are pinned. The
#:           default when the key is absent, so an existing registry renders exactly as
#:           it did; `climorc clusters pin-names` moves one to zonal.
NAMING_SCHEMES = ("zonal", "regional")
DEFAULT_NAMING = "regional"

#: The entry keys that pin, per cloud, what the naming scheme derives (entry key ->
#: normalized field). `pin_names` writes exactly these.
NAMED_BY_SCHEME = {
    "gcp": {"bucket": "gcs_bucket", "network": "network_name", "lustre_name": "lustre_name"},
    "aws": {"bucket": "s3_bucket", "project_name": "project_name"},
}


def naming_of(registry: dict) -> str:
    """The registry's naming scheme (see NAMING_SCHEMES)."""
    naming = (registry or {}).get("naming") or DEFAULT_NAMING
    if naming not in NAMING_SCHEMES:
        raise ClimorcError(f"naming: '{naming}' is not a naming scheme (want one of: {', '.join(NAMING_SCHEMES)})")
    return naming


def default_alias(zone: str, dev: bool = False) -> str:
    """The alias a cluster gets when none is given: ``<code><zone-letter>[-dev]``.

    The same on both clouds, and the same string as the cluster name without its
    ``cesm-`` prefix, so an alias and the cluster it names cannot drift apart:
    ``us-central1-a`` -> ``usc1a``, ``eu-north-1b`` (dev) -> ``eun1b-dev``.
    """
    region, letter = zone[:-1].rstrip("-"), zone[-1]
    return f"{region_code(region)}{letter}{'-dev' if dev else ''}"


def region_code(region: str) -> str:
    """Short form of a cloud region: ``asia-east1`` → ``ase1``, ``us-west2`` → ``usw2``.

    This is the abbreviation already threaded through bucket names, backend keys and
    cluster names, so deriving it is what lets a registry entry name only its zone.
    A region that does not follow the ``<area>-<direction><n>`` form is returned as
    given rather than mangled — a name climorc does not recognise is not one it should
    be inventing bucket names from.
    """
    if "-" not in region:
        return region
    head, tail = region.split("-", 1)
    return f"{head[:2]}{tail[0]}{re.sub(r'[^0-9]', '', tail)}"


#: Keys a derivable GCP cluster entry may set. Anything else is a typo, and a typo that
#: silently does nothing is worse than one that stops you: `gcs_bucket:` (the *normalized*
#: field name, and an easy thing to reach for) was accepted, ignored, and the bucket
#: derived instead -- so a cluster quietly wrote its output somewhere the operator never
#: named (#240).
#:
#: This list is asserted against what normalize_gcp actually reads, so the two cannot
#: drift; see tests/test_registry.py.
GCP_ENTRY_KEYS = frozenset(
    {
        "dedicated_identity",
        "image",
        "ansible_vars",
        "backend_prefix",
        "blueprint_vars",
        "bucket",
        "cesm_mods",
        "cluster_name",
        "config_batch",
        "config_machines",
        "controller",
        "default_partition",
        "dev",
        "extra_files",
        "gcluster_backend_prefix",
        "image_family",
        "lustre_name",
        "lustre_size",
        "network",
        "nodes",
        "partitions",
        "patches",
        "project",
        "region",
        "shape",
        "slurm_label",
        "subnetwork",
        "tasks_per_node",
        "tfvars",
        "zone",
    }
)

#: Same, for AWS.
AWS_ENTRY_KEYS = frozenset(
    {
        "accounting",
        "backend_key",
        "bucket",
        "cesm_mods",
        "cluster_name",
        "compute",
        "config_batch",
        "controller",
        "default_partition",
        "dev",
        "extra_files",
        "image",
        "key_name",
        "lustre_size",
        "nodes",
        "partitions",
        "profile",
        "project_name",
        "region",
        "scripts_checksums_secret_name",
        "secrets",
        "ssm_bucket",
        "tasks_per_node",
        "tfvars",
        "zone",
    }
)


# --- CESM mods (apply-cesm-mods defaults) ----------------------------------- #
#
# Declared once at the top of clusters.yaml for the whole org, optionally overridden
# per cluster. Reaches the cluster through Ansible (cesm-common writes
# /etc/profile.d/cesm-mods.sh); see docs/cesm-mods.md.

#: Keys a ``cesm_mods`` block may set.
CESM_MODS_KEYS = frozenset({"gh_org", "repo", "secret", "ref", "aliases"})

#: Keys one ``cesm_mods.aliases`` entry may set.
CESM_MODS_ALIAS_KEYS = frozenset({"url", "secret"})

_CESM_MODS_ALIAS_NAME = re.compile(r"^[A-Za-z0-9._-]+$")

#: Characters a cesm_mods value may not carry. Whitespace and commas separate
#: CESM_MODS_ALIASES entries; quotes, ``$``, backticks and backslashes would break
#: out of the ``export X="..."`` line Ansible writes into /etc/profile.d.
_CESM_MODS_FORBIDDEN = re.compile(r"""[\s,"'`$\\]""")


def _mods_error(where: str, msg: str) -> ClimorcError:
    return ClimorcError(f"cesm_mods ({where}): {msg}")


def _check_mods_keys(where: str, block: dict, allowed: frozenset[str]) -> None:
    unknown = sorted(set(block) - allowed)
    if not unknown:
        return
    hints = []
    for key in unknown:
        near = difflib.get_close_matches(key, sorted(allowed), n=1, cutoff=0.6)
        hints.append(f"'{key}'" + (f" (did you mean '{near[0]}'?)" if near else ""))
    known = ", ".join(sorted(allowed))
    raise _mods_error(where, f"sets {', '.join(hints)}, which climorc does not read. Known keys: {known}.")


def _check_mods_value(where: str, key: str, value) -> str:
    if not isinstance(value, str) or not value:
        raise _mods_error(where, f"'{key}' must be a non-empty string, got {value!r}")
    bad = _CESM_MODS_FORBIDDEN.search(value)
    if bad:
        raise _mods_error(
            where,
            f"'{key}' value {value!r} contains {bad.group()!r}; cesm_mods values may not contain "
            "whitespace, commas, quotes, '$', '`' or '\\' (they are written into a shell profile).",
        )
    return value


def _validate_cesm_mods(where: str, block) -> dict:
    """Check one ``cesm_mods`` block and return it in canonical form.

    Canonical: only the keys that are set, ``aliases`` as ``{name: {url[, secret]}}``.
    """
    if not isinstance(block, dict):
        raise _mods_error(where, f"must be a mapping, got {type(block).__name__}")
    _check_mods_keys(where, block, CESM_MODS_KEYS)
    out: dict = {}
    for key in ("gh_org", "repo", "secret", "ref"):
        if block.get(key) is not None:
            out[key] = _check_mods_value(where, key, block[key])
    if "secret" in out and "#" in out["secret"]:
        raise _mods_error(where, f"'secret' {out['secret']!r} may not contain '#'")
    aliases = block.get("aliases")
    if aliases is None:
        return out
    if not isinstance(aliases, dict):
        kind = type(aliases).__name__
        raise _mods_error(where, f"'aliases' must be a mapping of name -> {{url, secret}}, got {kind}")
    out["aliases"] = {}
    for name, spec in aliases.items():
        name = str(name)
        if not _CESM_MODS_ALIAS_NAME.match(name):
            raise _mods_error(where, f"alias name {name!r} must match {_CESM_MODS_ALIAS_NAME.pattern}")
        here = f"{where}, alias '{name}'"
        if not isinstance(spec, dict):
            raise _mods_error(here, f"must be a mapping with 'url' (and optionally 'secret'), got {spec!r}")
        _check_mods_keys(here, spec, CESM_MODS_ALIAS_KEYS)
        if spec.get("url") is None:
            raise _mods_error(here, "'url' is required")
        alias = {"url": _check_mods_value(here, "url", spec["url"])}
        if "#" in alias["url"]:
            raise _mods_error(here, f"'url' {alias['url']!r} may not contain '#' (it separates the secret)")
        if spec.get("secret") is not None:
            alias["secret"] = _check_mods_value(here, "secret", spec["secret"])
            if "#" in alias["secret"]:
                raise _mods_error(here, f"'secret' {alias['secret']!r} may not contain '#'")
        out["aliases"][name] = alias
    return out


def resolve_cesm_mods(alias: str, default, override) -> dict | None:
    """The cesm_mods a cluster gets: its own block merged over the top-level one.

    Scalar keys replace; ``aliases`` merge by name, the cluster's entry winning.
    ``None`` means clusters.yaml declares no cesm_mods for this cluster at all --
    the caller then falls back to the deprecated ``CLIMORC_CESM_MODS_*`` settings.
    An explicit empty block (``cesm_mods: {}``) *is* a declaration: no mods repo.
    """
    if default is None and override is None:
        return None
    base = _validate_cesm_mods("top level", default) if default is not None else {}
    mine = _validate_cesm_mods(f"cluster '{alias}'", override) if override is not None else {}
    merged = {**base, **{k: v for k, v in mine.items() if k != "aliases"}}
    if "aliases" in base or "aliases" in mine:
        merged["aliases"] = {**base.get("aliases", {}), **mine.get("aliases", {})}
    return merged


def cesm_mods_aliases_str(aliases: dict) -> str:
    """Serialize resolved aliases into apply-cesm-mods' ``name=url[#secret]`` list."""
    return " ".join(f"{n}={a['url']}" + (f"#{a['secret']}" if a.get("secret") else "") for n, a in aliases.items())


def _with_cesm_mods(cfg: dict, alias: str, default, override) -> dict:
    """Attach the resolved cesm_mods to a normalized config (omitted when undeclared)."""
    mods = resolve_cesm_mods(alias, default, override)
    cfg.pop("cesm_mods", None)
    if mods is not None:
        cfg["cesm_mods"] = mods
    return cfg


def _reject_unknown_keys(alias: str, entry: dict, allowed: frozenset[str], cloud: str) -> None:
    """Fail on a key climorc does not read, suggesting the one that was meant.

    Only derivable entries are checked: an entry that opts out of derivation
    (``deployment_dir``/``ansible_inventory``) is the operator's own, and passing it
    through untouched is the documented contract.
    """
    unknown = sorted(set(entry) - allowed)
    if not unknown:
        return
    hints = []
    for key in unknown:
        near = difflib.get_close_matches(key, sorted(allowed), n=1, cutoff=0.6)
        hints.append(f"'{key}'" + (f" (did you mean '{near[0]}'?)" if near else ""))
    raise ClimorcError(
        f"{cloud} cluster '{alias}' sets {', '.join(hints)}, which climorc does not read. "
        f"Known keys: {', '.join(sorted(allowed))}."
    )


def is_derivable(entry: dict) -> bool:
    """Whether climorc should expand an entry rather than take it as written.

    Two things disqualify an entry: naming a ``deployment_dir``/``ansible_inventory``
    (the operator maintains those directories), or omitting ``zone`` — the seed every
    derivation starts from. Anything else is passed through untouched, so a registry
    written against the older schema keeps working exactly as it did.
    """
    return "zone" in entry and not any(k in entry for k in EXPLICIT_KEYS)


def _dev(entry: dict, alias: str) -> bool:
    """Whether an entry is a dev cluster.

    Taken from ``dev: true`` when given, else from the alias suffix — the convention
    :func:`climorc.common.lifecycle.is_prod` already gates prod teardown on.
    """
    return bool(entry.get("dev", alias.endswith("-dev")))


def _resolve_partitions(alias: str, entry: dict) -> tuple[str, list[str], str, dict]:
    """The partitions a cluster has, from either ``partitions:`` or ``shape:``.

    ``partitions:`` is the direct form -- name the compute you want and climorc derives
    the rest from the capability table::

        <alias>: {zone: <zone>, partitions: {h4d: {default: true}, c2d: {}}}

    ``shape:`` stays as a shorthand for the two curated combinations, so no existing
    registry has to be rewritten. It is *sugar over the same list*, not a separate code
    path: both end up as a partition list plus the template that can wire it.

    The template is still chosen from the shape, because the module wiring for an RDMA
    vNIC is not something a list can express yet -- a partition set that no template
    covers is rejected by name rather than silently rendered wrong (#224).
    """
    declared = entry.get("partitions")
    if declared is None:
        shape = entry.get("shape", "multi")
        if shape not in GCP_SHAPES:
            raise ClimorcError(f"unknown shape '{shape}' for cluster '{alias}' (have: {', '.join(GCP_SHAPES)})")
        blueprint, parts = GCP_SHAPES[shape]
        return shape, list(parts), blueprint, {}

    if entry.get("shape"):
        raise ClimorcError(f"cluster '{alias}' sets both 'partitions' and 'shape'; keep one")
    # dict form ({h4d: {...}}) or plain list ([h4d, c2d]); the dict carries per-partition
    # options, the list is the same thing with no options.
    if isinstance(declared, dict):
        names, opts = list(declared), {k: (v or {}) for k, v in declared.items()}
    else:
        names, opts = list(declared), {}
    if not names:
        raise ClimorcError(f"cluster '{alias}' declares an empty 'partitions'")
    for name in names:
        machines.gcp_family(name)  # rejects an unknown family by name, with the list

    # Find the shape whose partition set matches, so the right template is used. An
    # unmatched set is an error rather than a guess: picking a template that lacks a
    # partition's module wiring would render a cluster missing that compute entirely.
    want = set(names)
    for shape, (blueprint, parts) in GCP_SHAPES.items():
        if set(parts) == want:
            return shape, list(parts), blueprint, opts
    have = "; ".join(f"{s}={'+'.join(p)}" for s, (_, p) in GCP_SHAPES.items())
    raise ClimorcError(
        f"cluster '{alias}' declares partitions {'+'.join(sorted(want))}, which no blueprint "
        f"template covers (have: {have}). Adding one is a template change, not config."
    )


def normalize_gcp(
    alias: str,
    entry: dict,
    *,
    prefix: str,
    project: str,
    image_family: str = DEFAULT_GCP_IMAGE_FAMILY,
    cesm_mods: dict | None = None,
    naming: str = DEFAULT_NAMING,
) -> dict:
    """Expand a GCP registry entry into the full config the CLI consumes.

    ``image_family`` is the cloud-wide family (``gcp.image_family``); a cluster's own
    ``image_family`` wins over it. ``cesm_mods`` is the registry's top-level block,
    which the entry's own ``cesm_mods`` is merged over.
    """
    if not is_derivable(entry):
        return _with_cesm_mods({"alias": alias, "cloud": "gcp", **entry}, alias, cesm_mods, entry.get("cesm_mods"))
    _reject_unknown_keys(alias, entry, GCP_ENTRY_KEYS, "GCP")
    if entry.get("dedicated_identity") is not None and not isinstance(entry["dedicated_identity"], bool):
        raise ClimorcError("dedicated_identity must be a YAML boolean")
    if (entry.get("tfvars") or {}).get("isolated_readiness") and not entry.get("dedicated_identity"):
        raise ClimorcError("isolated_readiness requires dedicated_identity: true")
    if entry.get("ansible_vars") is not None and not isinstance(entry["ansible_vars"], dict):
        raise ClimorcError("ansible_vars must be a mapping")

    zone = entry["zone"]
    region = entry.get("region") or zone.rsplit("-", 1)[0]
    code = region_code(region)
    zone_letter = zone[-1]
    dev = _dev(entry, alias)
    suffix = "-dev" if dev else ""
    ident = f"{code}{zone_letter}{suffix}"
    cluster_name = entry.get("cluster_name") or f"cesm-{ident}"
    # Names of the cluster's own resources: the zone's ident, or (regional, before 0.4.0)
    # the region code + tier. See NAMING_SCHEMES.
    zonal = naming == "zonal"
    scope = ident if zonal else f"{code}{suffix}"
    shape, partitions, blueprint, part_opts = _resolve_partitions(alias, entry)
    default_partition = entry.get("default_partition") or next(
        (p for p in partitions if part_opts.get(p, {}).get("default")), partitions[0]
    )
    tier = "dev" if dev else "prod"
    max_nodes = {p: DEFAULT_MAX_NODES[tier].get(p, DEFAULT_MAX_NODES[tier]["h4d"]) for p in partitions}
    max_nodes.update({p: o["max_nodes"] for p, o in part_opts.items() if o.get("max_nodes")})
    max_nodes.update(entry.get("nodes") or {})

    partition_conf = {}
    for name, options in part_opts.items():
        conf = options.get("partition_conf", {})
        if not isinstance(conf, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in conf.items()):
            raise ClimorcError(f"partition '{name}' partition_conf must be a string-to-string mapping")
        if conf:
            partition_conf[name] = dict(conf)

    cfg = {
        "alias": alias,
        "cloud": "gcp",
        "ident": ident,
        "zone": zone,
        "region": region,
        "region_code": code,
        "dev": dev,
        "environment": tier,
        "cluster_name": cluster_name,
        "project": entry.get("project") or project,
        "naming": naming,
        "gcs_bucket": entry.get("bucket") or f"{prefix}-model-data-{scope}",
        "tasks_per_node": entry.get("tasks_per_node") or TASKS_PER_NODE[default_partition],
        "default_partition": default_partition,
        "shape": shape,
        "blueprint": blueprint,
        "partitions": list(partitions),
        "partition_conf": partition_conf,
        "max_nodes": max_nodes,
        "controller_machine_type": entry.get("controller") or DEFAULT_CONTROLLER_MACHINE_TYPE,
        # The custom image family every controller and compute node boots from (#238).
        # Dev boots images under test, prod the promoted ones; `image_family:` wins.
        "image_family": entry.get("image_family")
        or (gcp_test_family if dev else str)(image_family or DEFAULT_GCP_IMAGE_FAMILY),
        # The VPC may predate the naming convention on an existing cluster, so it can
        # be named rather than derived; the subnet does follow the deployment name.
        "network_name": entry.get("network") or f"cesm-vpc-{scope}",
        "subnetwork_name": entry.get("subnetwork") or f"{cluster_name}-controller-subnet",
        "lustre_name": entry.get("lustre_name") or (f"cesm-lustre-{ident}" if zonal else f"cesm-lustre{suffix}"),
        # Slurm labels the toolkit sets on instances: the cluster name, alphanumeric.
        "slurm_label": entry.get("slurm_label") or f"cesm{code}{zone_letter}{'d' if dev else ''}",
        "backend_prefix": entry.get("backend_prefix") or f"gcp/cesm-hpc/{ident}",
        "gcluster_backend_prefix": entry.get("gcluster_backend_prefix") or f"gcp/cesm-hpc-gcluster/{ident}",
        # GCP renders its CIME batch XML from the partition list, so there is no file to
        # derive. Only an entry that wants the role's verbatim-copy path names one.
        "config_batch": entry.get("config_batch"),
        "config_machines": entry.get("config_machines") or "config_machines_h4d.xml",
        "tfvars": entry.get("tfvars") or {},
        # Escape hatch to the cluster layer, mirroring `tfvars` for the base-infra
        # layer. Anything in the shape template's `vars:` block can be overridden for
        # one cluster -- lustre_size_gib, the machine types, rdma_net_range -- without
        # editing a template that every cluster of that shape shares. Applied last, so
        # it also wins over the derived values above when an operator means it to.
        "dedicated_identity": entry.get("dedicated_identity"),
        "image": entry.get("image"),
        "ansible_vars": entry.get("ansible_vars"),
        # `lustre_size` (GiB) is the blueprint's lustre_size_gib; blueprint_vars still wins.
        "blueprint_vars": {
            **({"lustre_size_gib": entry["lustre_size"]} if entry.get("lustre_size") else {}),
            **(entry.get("blueprint_vars") or {}),
        },
        # Vendored slurm-gcp patches this cluster opts into, by filename in
        # gcp/terraform/cesm-hpc/patches/. Opt-in per cluster so a fix can ride dev
        # before prod. See "Vendored slurm-gcp Patches" in AGENTS.md.
        "patches": list(entry.get("patches") or []),
        # Extra Terraform files to place in the rendered root, by filename in
        # <cloud>/terraform/cesm-hpc/extras/ -- typically a one-time `moved.tf`: omitting
        # a live `moved` block makes Terraform plan destroy+create instead of a rename.
        # Named per cluster because state migrations are per cluster.
        "extra_files": list(entry.get("extra_files") or []),
    }
    # apply-cesm-mods defaults for this cluster (see resolve_cesm_mods).
    return _with_cesm_mods(cfg, alias, cesm_mods, entry.get("cesm_mods"))


#: Options an AWS partition may set. `type` is the instance type (default: the key, when
#: the key is one); `compute_resource` pins the ParallelCluster compute-resource name of a
#: queue that already exists (default: the queue name). Renaming either on a running
#: cluster means stopping its compute fleet.
AWS_PARTITION_KEYS = frozenset({"type", "default", "max_nodes", "compute_resource"})

_AWS_QUEUE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,24}$")


def _resolve_aws_partitions(alias: str, entry: dict, tier: str) -> list[dict]:
    """The AWS cluster's Slurm queues, the default first.

    Same shape as GCP's ``partitions:``: a list of instance types, or a mapping whose
    keys are instance types (``hpc7a.96xlarge: {default: true}``) or queue names with a
    ``type:`` (``production: {type: hpc7a.96xlarge}``). ``compute: <type>`` is shorthand
    for a one-queue ``partitions: [<type>]``.
    """
    declared, compute = entry.get("partitions"), entry.get("compute")
    if declared and compute:
        raise ClimorcError(f"AWS cluster '{alias}' sets both 'partitions' and 'compute'; keep one")
    if not declared and not compute:
        # No default: which compute to run is a capacity and cost decision, and
        # `climorc clusters add` composes it from what the zone offers.
        raise ClimorcError(
            f"AWS cluster '{alias}' names no compute. Set `partitions:` (e.g. "
            f"[{', '.join(list(machines.AWS_FAMILIES)[:2])}]), or run `climorc clusters add`."
        )
    declared = declared or [compute]
    items = [(k, v or {}) for k, v in declared.items()] if isinstance(declared, dict) else [(k, {}) for k in declared]
    if not items:
        raise ClimorcError(f"AWS cluster '{alias}' declares an empty 'partitions'")

    nodes = entry.get("nodes")
    queues = []
    for key, opts in items:
        unknown = set(opts) - AWS_PARTITION_KEYS
        if unknown:
            raise ClimorcError(
                f"AWS cluster '{alias}' partition '{key}': unknown key(s) {', '.join(sorted(unknown))} "
                f"(known: {', '.join(sorted(AWS_PARTITION_KEYS))})"
            )
        if "." in key:
            instance_type, name = opts.get("type") or key, machines.aws_queue_name(key)
        elif opts.get("type"):
            instance_type, name = opts["type"], key
        else:
            raise ClimorcError(
                f"AWS cluster '{alias}' partition '{key}' needs a `type:` (an instance type), "
                "or use the instance type itself as the key"
            )
        if not _AWS_QUEUE_NAME.match(name):
            raise ClimorcError(f"AWS cluster '{alias}': '{name}' is not a valid queue name (a-z, 0-9, -; 25 max)")
        max_nodes = nodes.get(name) or nodes.get(key) if isinstance(nodes, dict) else nodes
        queues.append(
            {
                "name": name,
                "compute_resource": opts.get("compute_resource") or name,
                "instance_type": instance_type,
                "min_count": 0,
                "max_count": opts.get("max_nodes") or max_nodes or DEFAULT_AWS_MAX_NODES[tier],
                "default": bool(opts.get("default")),
            }
        )
    names = [q["name"] for q in queues]
    if len(set(names)) != len(names):
        raise ClimorcError(f"AWS cluster '{alias}' declares a queue name twice: {', '.join(names)}")
    wanted = entry.get("default_partition") or next((q["name"] for q in queues if q["default"]), names[0])
    if wanted not in names:
        raise ClimorcError(f"AWS cluster '{alias}': default_partition '{wanted}' is not one of {', '.join(names)}")
    # ParallelCluster makes the first queue Slurm's default partition.
    queues.sort(key=lambda q: q["name"] != wanted)
    for q in queues:
        q["default"] = q["name"] == wanted
    return queues


#: Secrets Manager secrets every AWS head node reads, beside the cesm_mods deploy keys.
#: None: the collector ships with the node's own role and needs no credentials.
AWS_BASE_SECRETS: tuple[str, ...] = ()

#: The analysis-workstation IAM role the first cluster in an account creates. IAM is
#: account-wide, so every other cluster in the account names its own.
AWS_WORKSTATION_ROLE = "ParallelClusterS3Access"


def cesm_mods_secret_names(mods: dict | None) -> list[str]:
    """The deploy-key secrets a ``cesm_mods`` block names: the default repo's, then each alias's."""
    mods = mods or {}
    names = [mods.get("secret"), *(a.get("secret") for a in (mods.get("aliases") or {}).values())]
    return list(dict.fromkeys(n for n in names if n))


def _aws_secret_names(cfg: dict, extra) -> list[str]:
    """Secrets the head node may read: cesm_mods deploy keys, the base set, then `secrets:`."""
    names = [*cesm_mods_secret_names(cfg.get("cesm_mods")), *AWS_BASE_SECRETS, *(extra or [])]
    return list(dict.fromkeys(n for n in names if n))


def share_account_resources(configs: dict) -> dict:
    """Mark the AWS clusters that share an account with an earlier one.

    Some resources exist once per account and region (the EC2 key pair, the Session
    Manager preferences document, its KMS key and log group, GuardDuty) and one once
    per account (the workstation IAM role). The first cluster creates them; a second
    cluster in the same account must reuse them, or its apply fails on a name that
    already exists. climorc approximates "account" by AWS profile.

    The owner of a group is its first prod cluster in registry order, else its first.
    A guest gets ``account_owner`` (that owner's alias, project and bucket); every
    cluster gets ``workstation_role``. Mutates and returns ``configs``.
    """

    def owner_of(members: list[dict]) -> dict:
        return next((c for c in members if not c["dev"]), members[0])

    derived = [c for c in configs.values() if c.get("ident")]
    by_account: dict[str, list[dict]] = {}
    for c in derived:
        by_account.setdefault(c["profile"], []).append(c)
    for members in by_account.values():
        role_owner = owner_of(members)
        for c in members:
            c["workstation_role"] = AWS_WORKSTATION_ROLE if c is role_owner else f"{AWS_WORKSTATION_ROLE}-{c['ident']}"
        by_region: dict[str, list[dict]] = {}
        for c in members:
            by_region.setdefault(c["region"], []).append(c)
        for group in by_region.values():
            owner = owner_of(group)
            for c in group:
                if c is owner:
                    continue
                c["account_owner"] = {k: owner[k] for k in ("alias", "project_name", "s3_bucket")}
                if not c["explicit_ssm_bucket"]:
                    # Session Manager stages transfers through one bucket per account.
                    c["ssm_bucket"] = owner["s3_bucket"]
    return configs


def normalize_aws(
    alias: str,
    entry: dict,
    *,
    prefix: str,
    profile: str,
    cesm_mods: dict | None = None,
    naming: str = DEFAULT_NAMING,
) -> dict:
    """Expand an AWS registry entry into the full config the CLI consumes."""
    if not is_derivable(entry):
        return _with_cesm_mods({"alias": alias, "cloud": "aws", **entry}, alias, cesm_mods, entry.get("cesm_mods"))
    _reject_unknown_keys(alias, entry, AWS_ENTRY_KEYS, "AWS")

    zone = entry["zone"]
    region = entry.get("region") or zone[:-1]
    code = region_code(region)
    zone_letter = zone[-1]
    dev = _dev(entry, alias)
    ident = f"{code}{zone_letter}{'-dev' if dev else ''}"
    # The same rule as GCP: cesm-<code><zone-letter>[-dev]. AWS prod clusters built
    # before it was shared carry a -prod suffix; their entries pin `cluster_name`.
    cluster_name = entry.get("cluster_name") or f"cesm-{ident}"
    zonal = naming == "zonal"
    bucket = entry.get("bucket") or f"{prefix}-model-data-{ident if zonal else code + ('-dev' if dev else '')}"
    queues = _resolve_aws_partitions(alias, entry, "dev" if dev else "prod")
    default = queues[0]
    for q in queues:
        # A guessed rank count is the #223 failure: CESM would place the wrong number of
        # ranks on every node. `tasks_per_node:` vouches for the default queue only.
        cores = AWS_TASKS_PER_NODE.get(q["instance_type"]) or (q["default"] and entry.get("tasks_per_node"))
        if not cores:
            raise ClimorcError(
                f"AWS cluster '{alias}': climorc does not know how many cores {q['instance_type']} "
                "has. Add the type to machines.AWS_FAMILIES (or, for the default partition only, "
                "set `tasks_per_node:`)."
            )
        q["cores"] = cores
    tasks_per_node = entry.get("tasks_per_node") or default["cores"]

    cfg = {
        "alias": alias,
        "cloud": "aws",
        "ident": ident,
        "region": region,
        "region_code": code,
        "compute_az": zone,
        "dev": dev,
        "environment": "dev" if dev else "prod",
        "cluster_name": cluster_name,
        "profile": entry.get("profile") or profile,
        "naming": naming,
        "s3_bucket": bucket,
        # SSM file transfers stage through a bucket the head node can write. It
        # defaults to the cluster's own, but a dev cluster may share prod's.
        "ssm_bucket": entry.get("ssm_bucket") or bucket,
        "compute_instance_type": default["instance_type"],
        "tasks_per_node": tasks_per_node,
        "default_partition": default["name"],
        "partitions": [q["name"] for q in queues],
        "aws_queues": queues,
        # Optional sizing and features; unset means the Terraform default.
        "controller": entry.get("controller"),
        "lustre_size": entry.get("lustre_size"),
        "image": entry.get("image"),
        "accounting": bool(entry.get("accounting")),
        "explicit_ssm_bucket": bool(entry.get("ssm_bucket")),
        "workstation_role": AWS_WORKSTATION_ROLE,
        # Conventions, so a new cluster does not have to restate them. AGENTS.md
        # documents the secret name as {deployment_name}-scripts-checksums; the key
        # pair and project name follow the same shape. All three stay overridable
        # because a cluster that predates a convention keeps its old name.
        # It prefixes IAM names, which are account-wide: zonal naming keeps two clusters
        # in one account apart, regional gives one per tier per account.
        "project_name": entry.get("project_name")
        or (f"cesm-hpc-{ident}" if zonal else ("cesm-hpc-dev" if dev else "cesm-hpc")),
        "scripts_checksums_secret_name": entry.get("scripts_checksums_secret_name")
        or f"{cluster_name}-scripts-checksums",
        # No key by default: every connection is SSM (keyless), and ParallelCluster
        # needs no key pair. A cluster created with one keeps it (ParallelCluster cannot
        # change a head node's key), so such an entry pins `key_name:`.
        "key_name": entry.get("key_name") or "",
        # ParallelCluster state lives under the suffix-free key for prod; changing the
        # derivation would orphan existing clusters' state.
        "backend_key": entry.get("backend_key") or f"aws/cesm-hpc/{ident}/terraform.tfstate",
        "config_batch": entry.get("config_batch") or "config_batch.xml",
        "tfvars": entry.get("tfvars") or {},
        # See the GCP normalizer: extra Terraform files from
        # aws/terraform/cesm-hpc/extras/.
        "extra_files": list(entry.get("extra_files") or []),
    }
    # apply-cesm-mods defaults for this cluster (see resolve_cesm_mods).
    cfg = _with_cesm_mods(cfg, alias, cesm_mods, entry.get("cesm_mods"))
    cfg["secret_names"] = _aws_secret_names(cfg, entry.get("secrets"))
    return cfg


def normalize(cloud: str, alias: str, entry: dict, **kwargs) -> dict:
    """Expand a registry entry for either cloud."""
    return normalize_gcp(alias, entry, **kwargs) if cloud == "gcp" else normalize_aws(alias, entry, **kwargs)


def pin_names(registry: dict, normalize_kwargs: dict) -> dict[str, dict[str, dict]]:
    """What each cluster must pin to keep its current names under ``naming: zonal``.

    ``{cloud: {alias: {entry_key: value}}}`` for every derivable cluster whose current
    name (under the registry's present scheme) differs from the zonal one and is not
    already pinned. Writing these and then ``naming: zonal`` renders every existing
    cluster exactly as before, while clusters added later get zonal names.
    ``normalize_kwargs`` maps a cloud to what ``normalize`` needs beyond the entry.
    """
    current = naming_of(registry)
    pins: dict[str, dict[str, dict]] = {}
    for cloud, keys in NAMED_BY_SCHEME.items():
        for alias, entry in ((registry.get(cloud) or {}).get("clusters") or {}).items():
            if not is_derivable(entry):
                continue
            now = normalize(cloud, alias, dict(entry), naming=current, **normalize_kwargs[cloud])
            then = normalize(cloud, alias, dict(entry), naming="zonal", **normalize_kwargs[cloud])
            need = {k: now[f] for k, f in keys.items() if k not in entry and now[f] != then[f]}
            if need:
                pins.setdefault(cloud, {})[alias] = need
    return pins


#: Per cloud, the normalized fields no two clusters may share, and the fields that
#: scope them (a Lustre name is per zone; an AWS project's IAM names are per account).
UNIQUE_NAMES = {
    "gcp": {"cluster_name": (), "gcs_bucket": (), "network_name": (), "backend_prefix": (), "lustre_name": ("zone",)},
    "aws": {"cluster_name": (), "s3_bucket": (), "backend_key": (), "project_name": ("profile",)},
}


def name_clashes(cloud: str, cfg: dict, others: dict) -> list[tuple[str, str, str]]:
    """``(field, value, other alias)`` for each name ``cfg`` would share with a cluster in ``others``."""
    clashes = []
    for field, scope in UNIQUE_NAMES[cloud].items():
        for alias, other in others.items():
            same = alias != cfg["alias"] and cfg.get(field) and other.get(field) == cfg.get(field)
            if same and all(other.get(s) == cfg.get(s) for s in scope):
                clashes.append((field, cfg[field], alias))
    return clashes
