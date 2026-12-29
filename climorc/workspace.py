"""Render a cluster's Terraform root and Ansible inventory from its registry entry.

A deployment directory is a *build artifact*, not source. Everything in one —
``backend.tf``, ``terraform.tfvars``, the gcluster blueprint, the inventory and its
``group_vars`` — is a mechanical function of the registry entry plus the templates
that ship with climorc, so climorc writes it into a cache directory at the moment it
is needed instead of asking an operator to keep a copy in version control.

That is what lets a config repo be one YAML file: no ``deployments/`` tree, no
``inventories/`` tree, and no symlinks back into the tool. It also removes the drift
those copies accumulate — hand-kept blueprints for otherwise identical clusters drift
apart in names and comments.

The workspace is disposable. Nothing authoritative lives here: Terraform and gcluster
state are both remote (``{prefix}-tfstate``), so deleting the whole directory costs a
re-render. ``$CLIMORC_WORKSPACE`` moves it; ``climorc clusters render`` materialises
it for inspection.
"""

import copy
import os
import shlex
import shutil
from pathlib import Path

import yaml

from climorc import machines, registry
from climorc.exceptions import ClimorcError
from climorc.utils.paths import tool_root

#: Directories/files a rendered deployment root reaches through, laid down once per
#: cloud as symlinks into the tool tree. Terraform resolves ``source = "../../modules"``
#: against the *deployment directory*, so the layout below (``<cloud>/deployments/<alias>``)
#: is what makes those relative sources resolve — the same depth the in-repo roots use.
_SHARED = {
    "aws": ("deployment-main.tf", "modules", "templates", "configs", "extras"),
    "gcp": ("deployment-main.tf", "modules", "configs", "deploy.sh", "patches", "extras"),
}


def workspace_root() -> Path:
    """Directory rendered deployments live in (``$CLIMORC_WORKSPACE``, else a cache dir)."""
    override = os.environ.get("CLIMORC_WORKSPACE")
    if override:
        return Path(override).expanduser().resolve()
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(cache).expanduser().resolve() / "climorc" / "workspace"


def plugin_cache_dir() -> Path:
    """Terraform's shared provider cache (``TF_PLUGIN_CACHE_DIR``), created on demand.

    Terraform refuses a cache directory that does not exist, so this makes it.
    """
    path = workspace_root() / ".terraform-plugins"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _link(link: Path, target: Path) -> None:
    """Point ``link`` at ``target``, replacing whatever was there."""
    if link.is_symlink() or link.exists():
        link.unlink() if link.is_symlink() or link.is_file() else shutil.rmtree(link)
    link.symlink_to(target)


def _cloud_root(cloud: str) -> Path:
    """The per-cloud workspace root, with the shared tool tree linked in."""
    root = workspace_root() / cloud
    (root / "deployments").mkdir(parents=True, exist_ok=True)
    src = tool_root() / cloud / "terraform" / "cesm-hpc"
    for name in _SHARED[cloud]:
        if (src / name).exists():
            _link(root / name, src / name)
    return root


def hcl(value, indent: str = "") -> str:
    """Render a Python value as an HCL literal for ``terraform.tfvars``.

    Every type Terraform has must be matched explicitly: the fallback quotes
    ``str(value)``, so an unhandled type does not fail, it silently produces a *string*.
    A ``map(string)`` input arriving as ``"{'demo': 'example'}"`` is the shape that bug
    takes (#263) -- Terraform rejects it at plan time, well after the file was written.

    ``indent`` is the prefix the enclosing container sits at, so a nested collection
    lines up under its key rather than flattening to column zero.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    inner = indent + "  "
    if isinstance(value, dict):
        # An empty object is the one case worth special-casing: `{}` is what a person
        # writes, and `{\n}` in a tfvars file reads like something went wrong.
        if not value:
            return "{}"
        body = "".join(f"{inner}{hcl(str(k))} = {hcl(v, inner)}\n" for k, v in value.items())
        return "{\n" + body + indent + "}"
    if isinstance(value, list | tuple):
        return "[\n" + "".join(f"{inner}{hcl(v, inner)},\n" for v in value) + indent + "]"
    return '"{}"'.format(str(value).replace('"', '\\"'))


def tfvars_body(values: dict) -> str:
    """A ``terraform.tfvars`` file body, aligned like the hand-written ones."""
    width = max((len(k) for k in values), default=0)
    return "".join(f"{k.ljust(width)} = {hcl(v)}\n" for k, v in values.items())


def gcp_tfvars(cfg: dict) -> dict:
    """Terraform inputs for a GCP cluster's base-infrastructure root."""
    values = {
        "project_id": cfg["project"],
        "region": cfg["region"],
        "zone": cfg["zone"],
        **({"environment": "dev"} if cfg["dev"] else {}),
        "deployment_name": cfg["cluster_name"],
        "network_name": cfg["network_name"],
        "gcs_data_bucket": cfg["gcs_bucket"],
        # Dev clusters are fully isolated from prod, down to their own VPC.
        **({"create_vpc": True} if cfg["dev"] else {}),
        "service_account_name": cfg["cluster_name"],
        "workstation_service_account_name": f"cesm-analysis-ws-{cfg['ident']}",
    }
    values.update(cfg.get("tfvars") or {})
    return values


def aws_tfvars(cfg: dict, *, prefix: str = "") -> dict:
    """Terraform inputs for an AWS cluster's ParallelCluster root.

    AWS carries more genuinely per-cluster settings than GCP (FSx sizing, GuardDuty,
    Slack routing, the AMI). Those come through the entry's ``tfvars:`` block rather
    than being invented here, so the registry stays the single place they live.
    """
    values = {
        # `prefix` is deliberately absent: climorc exports TF_VAR_prefix, so the org
        # name is never written into a file.
        "aws_region": cfg["region"],
        **({"aws_profile": cfg["profile"]} if cfg.get("profile") else {}),
        "environment": cfg["environment"],
        "project_name": cfg["project_name"],
        "cluster_name": cfg["cluster_name"],
        # Derived from the entry's `zone`. It was previously computed and then never
        # emitted, so every AWS cluster had to restate its own AZ in `tfvars`.
        "compute_availability_zone": cfg["compute_az"],
        # Every Slurm queue, the default first, from the same list CIME is rendered
        # from, so the cluster and the case cannot disagree about them (#228).
        "compute_queues": [
            {k: q[k] for k in ("name", "compute_resource", "instance_type", "min_count", "max_count")}
            for q in cfg["aws_queues"]
        ],
        "s3_data_bucket": cfg["s3_bucket"],
        "scripts_checksums_secret_name": cfg["scripts_checksums_secret_name"],
        "secret_names": cfg["secret_names"],
    }
    optional = {
        "controller": "head_node_instance_type",
        "lustre_size": "fsx_storage_capacity",
        "image": "custom_ami_id",
    }
    values.update({tf: cfg[key] for key, tf in optional.items() if cfg.get(key)})
    # Keyless unless the entry names a key; then the cluster creates that key pair
    # from ~/.ssh/<key>.pub (or reuses the account owner's, below).
    if cfg.get("key_name"):
        values["key_name"] = cfg["key_name"]
    else:
        values["create_key_pair"] = False
    if cfg.get("accounting"):
        values.update({"create_accounting_db": True, "enable_slurm_accounting": True})
    if cfg.get("workstation_role", registry.AWS_WORKSTATION_ROLE) != registry.AWS_WORKSTATION_ROLE:
        values["analysis_workstation_role_name"] = cfg["workstation_role"]
    owner = cfg.get("account_owner")
    if owner:
        # A second cluster in the account and region reuses what the first created
        # (registry.share_account_resources), and reads CESM input from its bucket.
        values.update(
            {
                "create_key_pair": False,
                "create_ssm_document": False,
                "enable_guardduty": False,
                "shared_ssm_kms_key_alias": f"alias/{owner['project_name']}-ssm-session",
                "shared_ssm_log_group_name": f"/aws/ssm/{owner['project_name']}",
                "s3_input_bucket": owner["s3_bucket"],
            }
        )
    # Last, so the entry's `tfvars` still wins over every derived value above.
    values.update(cfg.get("tfvars") or {})
    return values


def _backend_tf(cfg: dict) -> str:
    """The partial backend block for a deployment root.

    Only deployment identity is written; the bucket (and AWS profile) arrive at
    ``init`` time from settings, which is why one state bucket serves every root.
    """
    if cfg["cloud"] == "gcp":
        body = f'    prefix = "{cfg["backend_prefix"]}"'
        return f'terraform {{\n  backend "gcs" {{\n{body}\n  }}\n}}\n'
    body = f'    key     = "{cfg["backend_key"]}"\n    region  = "{cfg["region"]}"\n    encrypt = true'
    return f'terraform {{\n  backend "s3" {{\n{body}\n  }}\n}}\n'


def _add_c4d_partition(blueprint: dict, cfg: dict) -> None:
    """Extend the existing multi shape only when C4D is explicitly requested.

    Reuse non-RDMA module wiring; do not alter the legacy shape or its node IDs.
    Static nodes plus dynamic nodes equal the configured C4D ceiling.
    """
    family = machines.gcp_family("c4d")
    overrides = cfg.get("blueprint_vars") or {}
    static = overrides.get("c4d_static_nodes", 0)
    maximum = overrides.get("c4d_max_nodes", cfg["max_nodes"]["c4d"])
    if type(static) is not int or type(maximum) is not int or not 0 <= static <= maximum:
        raise ClimorcError("C4D requires integer counts: 0 <= c4d_static_nodes <= c4d_max_nodes")
    blueprint["vars"].update(
        {
            "c4d_machine_type": family["machine_type"],
            "c4d_disk_type": family["disk_type"],
            "c4d_static_nodes": static,
            "c4d_dynamic_nodes": maximum - static,
            "c4d_resume_timeout": 1800,
            "c4d_placement_max_distance": 1,
        }
    )
    for group in blueprint["deployment_groups"]:
        modules = group["modules"]
        by_id = {m["id"]: m for m in modules}
        if "c2d_nodeset" not in by_id:
            continue
        node = copy.deepcopy(by_id["c2d_nodeset"])
        node["id"] = "c4d_nodeset"
        node["settings"].update(
            {
                "machine_type": "$(vars.c4d_machine_type)",
                "disk_type": "$(vars.c4d_disk_type)",
                "bandwidth_tier": family["bandwidth_tier"],
                "advanced_machine_features": {"threads_per_core": 1},
                "node_count_static": "$(vars.c4d_static_nodes)",
                "node_count_dynamic_max": "$(vars.c4d_dynamic_nodes)",
                "placement_max_distance": "$(vars.c4d_placement_max_distance)",
            }
        )
        partition = copy.deepcopy(by_id["c2d_partition"])
        partition["id"] = "c4d_partition"
        partition["use"] = ["c4d_nodeset"]
        partition["settings"].update(
            {
                "partition_name": "c4d",
                "resume_timeout": "$(vars.c4d_resume_timeout)",
            }
        )
        index = modules.index(by_id["c2d_partition"]) + 1
        modules[index:index] = [node, partition]
        by_id["slurm_controller"]["use"].append("c4d_partition")
        return
    raise ClimorcError("C4D requires the multi blueprint's non-RDMA nodeset wiring")


#: The value a blueprint template gives a var climorc must fill.
RENDERED = "(rendered)"


#: What each labelled gcluster module is, as its `component` label (docs/cost.md#labels).
#: Not the controller: a label is part of its instance template, and a new template
#: replaces the controller of a running cluster. The Toolkit's own `ghpc_deployment`
#: and slurm-gcp's `slurm_instance_role` already name its cluster and role.
COMPONENT_OF_MODULE = {
    "schedmd-slurm-gcp-v6-nodeset": "compute",
    "managed-lustre": "storage",
}


def cluster_labels(cfg: dict) -> dict:
    """The labels climorc adds to a GCP cluster's resources (docs/cost.md#labels)."""
    return {
        "cluster": cfg["cluster_name"],
        "environment": cfg["environment"],
        "project": "cesm-hpc",
        "managed-by": "terraform",
    }


def render_blueprint(cfg: dict) -> dict:
    """The gcluster blueprint for a GCP cluster: a shape template with its vars replaced.

    The template holds the module wiring (which partitions exist, how the RDMA network
    and Lustre are attached); everything cluster-specific reaches it through
    ``$(vars.*)``. Optional C4D extends the non-RDMA module wiring explicitly;
    legacy shapes retain their original module structure.
    """
    template = tool_root() / "gcp" / "terraform" / "cesm-hpc" / "blueprints" / cfg["blueprint"]
    blueprint = yaml.safe_load(template.read_text())
    # Every partition the template wires gets its machine and disk type from the
    # capability table: machines.py is the only place an instance type is written.
    for family, caps in machines.GCP_FAMILIES.items():
        for key in ("machine_type", "disk_type"):
            if f"{family}_{key}" in blueprint["vars"]:
                blueprint["vars"][f"{family}_{key}"] = caps[key]
    blueprint["vars"].update(
        {
            "deployment_name": cfg["cluster_name"],
            "region": cfg["region"],
            "zone": cfg["zone"],
            # The Toolkit merges these into every module, the controller included, so
            # they stay as they were: changing them would replace a running cluster's
            # controller. The full set goes on each labelled module instead (below).
            "labels": {"environment": cfg["environment"]},
            "network_name": cfg["network_name"],
            "subnetwork_name": cfg["subnetwork_name"],
            "lustre_name": cfg["lustre_name"],
            "gcluster_backend_prefix": cfg["gcluster_backend_prefix"],
            "controller_machine_type": cfg["controller_machine_type"],
            "cesm_image_family": cfg["image_family"],
            **{f"{p}_max_nodes": n for p, n in cfg["max_nodes"].items()},
        }
    )
    if "c4d" in cfg["partitions"]:
        _add_c4d_partition(blueprint, cfg)
    # Applied last so an operator can override a derived value too. This is the
    # cluster-layer counterpart of `tfvars`: without it, changing one cluster's
    # Lustre tier or machine type means editing a template every cluster shares.
    blueprint["vars"].update(cfg.get("blueprint_vars") or {})
    left = sorted(k for k, v in blueprint["vars"].items() if v == RENDERED)
    if left:
        # A placeholder reaching gcluster would surface as a confusing API error (or,
        # for a zone, a cluster in the wrong place), so stop here and name it.
        raise ClimorcError(f"{cfg['blueprint']}: nothing renders {', '.join(left)}")
    if "c4d" in cfg["partitions"]:
        # Derived capacity must not be independently overridden past the ceiling.
        blueprint["vars"]["c4d_dynamic_nodes"] = (
            blueprint["vars"].pop("c4d_max_nodes") - blueprint["vars"]["c4d_static_nodes"]
        )
    # Structural settings belong in the renderer, never in post-render text patches.
    for group in blueprint["deployment_groups"]:
        for module in group["modules"]:
            source = module["source"]
            node = source.endswith("schedmd-slurm-gcp-v6-nodeset")
            controller = source.endswith("schedmd-slurm-gcp-v6-controller")
            settings = module.setdefault("settings", {})
            if source.endswith("schedmd-slurm-gcp-v6-partition"):
                name = settings.get("partition_name")
                conf = (cfg.get("partition_conf") or {}).get(name)
                if conf:
                    settings["partition_conf"] = {**settings.get("partition_conf", {}), **conf}
            if cfg.get("dedicated_identity"):
                account = gcp_tfvars(cfg)["service_account_name"]
                email = f"{account}@{cfg['project']}.iam.gserviceaccount.com"
                if node or controller:
                    settings["service_account_email"] = email
                if source.endswith("modules/scripts/startup-script"):
                    settings["bucket_viewers"] = [f"serviceAccount:{email}"]
                if controller:
                    settings["slurm_cluster_name"] = cfg["slurm_label"]
            if component := COMPONENT_OF_MODULE.get(source.rsplit("/", 1)[-1]):
                settings["labels"] = {**settings.get("labels", {}), **cluster_labels(cfg), "component": component}
            if cfg.get("image") and (node or controller):
                settings["instance_image"] = {"name": cfg["image"], "project": cfg["project"]}
    return blueprint


def _link_shared_config(link: Path, target: Path, *, required: bool, cloud: str) -> bool:
    """Link a shared CESM config, refusing to leave a DANGLING symlink behind.

    On AWS the role *copies* the batch file, so its absence is fatal and says so. On
    GCP the cesm-cime-config role renders the CIME XML from templates per (CESM version
    x partition) and only reads a file an entry names with ``config_batch:``; one that
    is named but missing is skipped rather than linked, since a dangling link in a
    rendered root is exactly the artefact nothing checks (#232's family).
    """
    if (link.parent / target).exists():
        _link(link, target)
        return True
    if required:
        raise ClimorcError(
            f"{cloud} cluster config '{target.name}' does not exist "
            f"(looked for {(link.parent / target).resolve()}). "
            "Add it, or name an existing one with `config_batch:` in clusters.yaml."
        )
    if link.is_symlink() or link.exists():
        link.unlink()
    return False


def render_deployment(cfg: dict, *, prefix: str) -> Path:
    """Write a cluster's Terraform root into the workspace and return its path."""
    cloud = cfg["cloud"]
    root = _cloud_root(cloud)
    dep = root / "deployments" / cfg["alias"]
    (dep / "configs").mkdir(parents=True, exist_ok=True)

    _link(dep / "main.tf", Path("../../deployment-main.tf"))
    (dep / "backend.tf").write_text(_backend_tf(cfg))
    values = gcp_tfvars(cfg) if cloud == "gcp" else aws_tfvars(cfg, prefix=prefix)
    (dep / "terraform.tfvars").write_text(tfvars_body(values))
    _render_extra_files(dep, cfg)

    # CESM XML configs are shared, but each root exposes them under fixed names so the
    # Terraform (and the Ansible that follows) need not know which regional variant.
    batch_link = dep / "configs" / "config_batch.xml"
    if cfg.get("config_batch"):
        _link_shared_config(
            batch_link,
            Path(f"../../../configs/{cfg['config_batch']}"),
            required=cloud == "aws",
            cloud=cloud,
        )
    elif batch_link.is_symlink() or batch_link.exists():
        batch_link.unlink()
    if cloud == "gcp":
        _link(dep / "configs" / "config_machines.xml", Path(f"../../../configs/{cfg['config_machines']}"))
        _link(dep / "deploy.sh", Path("../../deploy.sh"))
        _render_patches(dep, cfg)
        (dep / "blueprints").mkdir(exist_ok=True)
        (dep / "blueprints" / "cesm-slurm.yaml").write_text(
            yaml.safe_dump(render_blueprint(cfg), sort_keys=False, width=10_000)
        )
    return dep


def _render_extra_files(dep: Path, cfg: dict) -> None:
    """Link the extra Terraform files this cluster names, and drop ones it no longer does.

    A one-time ``moved.tf`` is the typical file. A ``moved`` block tells Terraform a
    resource was renamed; without it Terraform sees the old address gone and the new
    one absent from state and plans **destroy + create**. Rendering a root that quietly
    lacks one is the difference between a rename and losing a cluster, so a
    named-but-missing file is an error rather than a skip.
    """
    available = tool_root() / cfg["cloud"] / "terraform" / "cesm-hpc" / "extras"
    wanted = set(cfg.get("extra_files") or [])
    for stale in dep.glob("*.tf"):
        if stale.is_symlink() and stale.name not in wanted and stale.name != "main.tf":
            stale.unlink()
    for name in sorted(wanted):
        if not (available / name).exists():
            raise FileNotFoundError(f"cluster '{cfg['alias']}' names extra file '{name}', which is not in {available}")
        _link(dep / name, Path(f"../../extras/{name}"))


def _render_patches(dep: Path, cfg: dict) -> None:
    """Link the vendored slurm-gcp patches this cluster opts into.

    ``deploy.sh`` applies ``<deployment>/patches/*.patch`` to the tree gcluster
    generates, so the rendered root has to carry them or the cluster silently comes up
    running unpatched upstream code. A patch named in the registry but absent from the
    tool tree is an error, not a skip: the whole point of the mechanism is that a
    missing patch is loud.
    """
    patch_dir = dep / "patches"
    if patch_dir.is_symlink() or patch_dir.exists():
        shutil.rmtree(patch_dir) if patch_dir.is_dir() and not patch_dir.is_symlink() else patch_dir.unlink()
    if not cfg.get("patches"):
        return
    available = tool_root() / "gcp" / "terraform" / "cesm-hpc" / "patches"
    patch_dir.mkdir(parents=True)
    for name in cfg["patches"]:
        if not (available / name).exists():
            raise FileNotFoundError(f"cluster '{cfg['alias']}' names patch '{name}', which is not in {available}")
        _link(patch_dir / name, Path(f"../../../patches/{name}"))


def inventory_name(cfg: dict) -> str:
    """The ``deployment_name`` Ansible group_vars use (``<alias>`` → ``<alias>-prod``)."""
    return cfg["alias"] if cfg["dev"] else f"{cfg['alias']}-prod"


def _gcp_inventory(cfg: dict) -> dict:
    """Dynamic inventory matching the controller by the labels slurm-gcp sets on it."""
    inventory = {
        "plugin": "google.cloud.gcp_compute",
        "projects": [cfg["project"]],
        "zones": [cfg["zone"]],
        "filters": [
            f"labels.slurm_cluster_name = {cfg['slurm_label']}",
            "labels.slurm_instance_role = controller",
            "status = RUNNING",
        ],
        "auth_kind": "application",
        "hostnames": ["name"],
        "compose": {
            "ansible_host": "name",
            "ansible_python_interpreter": "'/usr/bin/python3.11'",
            # The IAP ProxyCommand MUST be composed here, not left to group_vars.
            #
            # `compose` values are Jinja *expressions*, so the quoted literal below
            # evaluates to the bare string ssh needs. The same text in group_vars is a
            # plain string that keeps its outer quotes, and ssh then hands bash one
            # quoted blob:
            #   /bin/bash: line 1: exec: gcloud compute start-iap-tunnel ...: not found
            #
            # Project and zone are interpolated as literals because the inventory
            # plugin does not template this field and compose runs before group_vars
            # load, so {{ gcp_project }} would not resolve here.
            "ansible_ssh_common_args": (
                "'-o ProxyCommand=\"gcloud compute start-iap-tunnel %h 22 "
                f"--listen-on-stdin --project={cfg['project']} --zone={cfg['zone']}\"'"
            ),
        },
        "groups": {"controller": "labels['slurm_instance_role'] == 'controller'"},
    }

    variables = cfg.get("ansible_vars") or {}
    if variables.get("climorc_gcloud_executable"):
        proxy = shlex.join(
            [
                variables["climorc_gcloud_executable"],
                "compute",
                "start-iap-tunnel",
                "%h",
                "22",
                "--listen-on-stdin",
                f"--project={cfg['project']}",
                f"--zone={cfg['zone']}",
            ]
        )
        inventory["compose"]["ansible_ssh_common_args"] = repr("-o ProxyCommand=" + shlex.quote(proxy))
    for key in ("ansible_user", "ansible_ssh_private_key_file", "ansible_ssh_common_args"):
        if key in variables:
            inventory["compose"][key] = repr(variables[key])
    return inventory


def _aws_partition_vars(cfg: dict) -> list[dict]:
    """The AWS cluster's Slurm queues as flat dicts, for the CIME config templates.

    One per entry in the cluster's `partitions:`, each with its own core count. A single
    core count for every queue is the #223/#225 failure, on AWS (#228): a case bound for a
    96-core queue was told it had 192 ranks per node.

    `rdma` is False for every entry: AWS uses EFA, which needs none of the ofi_rxm tuning
    the GCP templates gate on that flag, and the AWS templates do not reference it.
    """
    out = []
    for q in cfg["aws_queues"]:
        fam = machines.aws_family(q["instance_type"])
        out.append(
            {
                "name": q["name"],
                "machine_type": q["instance_type"],
                "cores": q["cores"],
                "rdma": False,
                "march": fam.get("march", ""),
                "mtune": fam.get("mtune", ""),
                "max_nodes": q["max_count"],
                "default": q["default"],
            }
        )
    return out


def _partition_vars(cfg: dict) -> list[dict]:
    """The cluster's partitions as flat dicts, for the CIME config templates.

    Each entry carries what a CIME machine stanza needs -- the Slurm partition name,
    the core count for MAX_TASKS_PER_NODE, the -march the CPU can legally execute, and
    whether it has an RDMA vNIC (which gates the ofi_rxm fabric tuning, #216).

    An explicit-schema entry carries no partition list; it falls back to the single
    default partition so an operator-maintained root keeps rendering exactly one
    machine stanza, as it did before.
    """
    default = cfg.get("default_partition")
    names = cfg.get("partitions") or ([default] if default else [])
    out = []
    for name in names:
        try:
            fam = machines.gcp_family(name)
        except KeyError:
            # A partition climorc has no capability entry for: emit what we know rather
            # than fail the render, and let the operator supply the rest.
            fam = {}
        out.append(
            {
                "name": name,
                "machine_type": fam.get("machine_type", ""),
                "cores": fam.get("cores", cfg.get("tasks_per_node")),
                "rdma": fam.get("rdma", False),
                "march": fam.get("march", ""),
                "mtune": fam.get("mtune", ""),
                "max_nodes": (cfg.get("max_nodes") or {}).get(name),
                "default": name == default,
            }
        )
    # Default partition first: CIME takes the first <queue> as the default, and the
    # bare machine name (no suffix) is the default partition's stanza.
    out.sort(key=lambda p: not p["default"])
    return out


def _gcp_configs_dir() -> Path:
    """Where the shared GCP CESM XML configs live in the tool tree."""
    return tool_root() / "gcp" / "terraform" / "cesm-hpc" / "configs"


def _gcp_group_vars(cfg: dict) -> dict:
    bucket = cfg["gcs_bucket"]
    configs = "{{ playbook_dir }}/../../terraform/cesm-hpc/configs"
    return {
        "prefix": "{{ lookup('env', 'CLIMORC_PREFIX') | default('myorg', true) }}",
        # GCP controllers use OS Login: each operator's Google identity maps to a POSIX
        # username, so it is resolved per-run rather than written down.
        "ansible_user": "{{ lookup('pipe', 'gcloud compute os-login describe-profile "
        '--format="value(posixAccounts[0].username)"\') }}',
        "deployment_name": inventory_name(cfg),
        "cluster_name": cfg["slurm_label"],
        # The `cluster` label on every signal the collector ships: the value the
        # cluster's billed resources carry, so telemetry and spend join on it.
        "cluster_label": cfg["cluster_name"],
        "gcp_project": "{{ lookup('env', 'CLIMORC_GCP_PROJECT') | default('', true) }}",
        "gcp_region": cfg["region"],
        "gcp_zone": cfg["zone"],
        "environment_tier": cfg["environment"],
        "cesm_input_bucket": f"gs://{bucket}/input",
        "cesm_output_bucket": f"gs://{bucket}",
        # Only meaningful on the role's COPIED path, which a derived cluster never takes
        # (it renders the CIME XML because `cluster_partitions` is always set). Passed
        # only for an entry that names an existing file with `config_batch:`.
        **(
            {"config_batch_src": f"{configs}/{cfg['config_batch']}"}
            if cfg.get("config_batch") and (_gcp_configs_dir() / cfg["config_batch"]).exists()
            else {}
        ),
        "config_machines_src": f"{configs}/{cfg['config_machines']}",
        "mach_base": "gcp-cluster-toolkit",
        "cime_machines_template": "{{ playbook_dir }}/../templates/cime/config_machines.xml.j2",
        # The partitions this cluster actually has, with the capability of each. The
        # CIME configs are rendered from this rather than copied from a fixed file, so
        # a job bound for h3 gets h3's core count and a legal -march instead of h4d's
        # (#225). Ordered with the default partition first.
        "cluster_partitions": _partition_vars(cfg),
        # Defined here rather than in the inventory's compose block so the project and
        # zone resolve: compose runs before group_vars load and cannot see them.
        "ansible_ssh_common_args": (
            "'-o ProxyCommand=\"gcloud compute start-iap-tunnel %h 22 --listen-on-stdin "
            "--project={{ gcp_project }} --zone={{ gcp_zone }}\"'"
        ),
    }


def _aws_inventory(cfg: dict) -> dict:
    """Dynamic inventory matching the head node by ParallelCluster's own tags."""
    profile = "{{ lookup('env', 'CLIMORC_AWS_DEFAULT_PROFILE') | default('', true) }}"
    return {
        "plugin": "amazon.aws.aws_ec2",
        "aws_profile": profile,
        "regions": [cfg["region"]],
        "filters": {
            "tag:parallelcluster:cluster-name": cfg["cluster_name"],
            "tag:parallelcluster:node-type": "HeadNode",
            "instance-state-name": "running",
        },
        "hostnames": ["instance-id"],
        "compose": {
            "ansible_aws_ssm_instance_id": "instance_id",
            "ansible_connection": "'community.aws.aws_ssm'",
            "ansible_aws_ssm_region": f"'{cfg['region']}'",
            "ansible_python_interpreter": "'/usr/bin/python3'",
        },
        "groups": {"head_node": "tags['parallelcluster:node-type'] == 'HeadNode'"},
    }


def _aws_group_vars(cfg: dict) -> dict:
    bucket = cfg["s3_bucket"]
    profile = "{{ lookup('env', 'CLIMORC_AWS_DEFAULT_PROFILE') | default('', true) }}"
    return {
        "prefix": "{{ lookup('env', 'CLIMORC_PREFIX') | default('myorg', true) }}",
        "deployment_name": inventory_name(cfg),
        "cluster_name": cfg["cluster_name"],
        # The `cluster` label on every signal (= the `Cluster` cost-allocation tag).
        "cluster_label": cfg["cluster_name"],
        "aws_region": cfg["region"],
        "aws_profile": profile,
        "environment_tier": cfg["environment"],
        # SSM file transfers stage through the cluster's own data bucket.
        "ansible_aws_ssm_bucket_name": cfg.get("ssm_bucket") or bucket,
        "ansible_aws_ssm_profile": "{{ lookup('env', 'CLIMORC_AWS_DEFAULT_PROFILE') | default(omit, true) }}",
        "cesm_input_bucket": f"s3://{bucket}/cesm-input",
        "cesm_output_bucket": f"s3://{bucket}",
        # Switches the cesm-cime-config role from its copy: branch to its rendered one,
        # so AWS gets one CIME machine stanza per queue instead of one that claims every
        # queue is 192 cores (#228). Also brings `--cpus-per-task` with it, which lives
        # in the rendered batch template and never reached AWS (#216 part C).
        "cluster_partitions": _aws_partition_vars(cfg),
        # The CIME machine name every stanza attaches to.
        "mach_base": "aws-pcluster",
        # OpenMPI over EFA: the rendered compilers must not search GCP's Intel MPI first,
        # or mpif90 links the image's Intel libmpi.so.12 and every CESM build fails.
        "cime_mpi_lib_dirs": ["/opt/amazon/efa/lib64"],
        # config_machines.xml is the one CIME file that genuinely differs per cloud, so
        # each cloud keeps its own beside its playbooks rather than in the shared role:
        # GCP is the cesm-mpirun wrapper over Cloud RDMA, AWS is OpenMPI over EFA.
        "cime_machines_template": "{{ playbook_dir }}/../templates/cime/config_machines.xml.j2",
    }


def render_inventory(cfg: dict) -> Path:
    """Write a cluster's Ansible inventory into the workspace and return its path.

    The playbooks and roles stay in the tool tree; only the inventory — which is pure
    per-cluster configuration — is rendered.
    """
    cloud = cfg["cloud"]
    inv_dir = workspace_root() / cloud / "inventories" / cfg["alias"]
    (inv_dir / "group_vars").mkdir(parents=True, exist_ok=True)
    name, inventory, group_vars = (
        ("gcp_compute.yml", _gcp_inventory(cfg), _gcp_group_vars(cfg))
        if cloud == "gcp"
        else ("aws_ec2.yml", _aws_inventory(cfg), _aws_group_vars(cfg))
    )
    header = f"---\n# Rendered by climorc from the '{cfg['alias']}' registry entry. Edits are overwritten.\n"
    (inv_dir / name).write_text(header + yaml.safe_dump(inventory, sort_keys=False, width=10_000))
    (inv_dir / "group_vars" / "all.yml").write_text(header + yaml.safe_dump(group_vars, sort_keys=False, width=10_000))
    return inv_dir / name
