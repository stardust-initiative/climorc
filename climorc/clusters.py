"""``climorc clusters`` — see, inspect, materialise and discover the registry.

Most of this exists so the registry can stay small without becoming opaque: when the
tool derives a dozen values from two lines of YAML, an operator needs a way to ask
what it derived (``show``) and to look at the files it will hand Terraform
(``render``).

``discover`` closes the other end. A scientist has no reason to own a registry at
all: the clusters already exist and both clouds can be asked what is running, so one
command writes a usable registry to the user config directory and the CLI works with
no repo, no ``.env`` and no Terraform anywhere near it.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import typer
import yaml

from climorc import discovery, machines, registry
from climorc.config import registry_data, settings
from climorc.exceptions import ClimorcError
from climorc.utils.console import console
from climorc.utils.paths import own_tool, user_config_dir, writable_root
from climorc.workspace import render_deployment, render_inventory

app = typer.Typer(help="Inspect the cluster registry (list, show, render, discover)")


def _all_clusters() -> list[tuple[str, str, dict]]:
    return [
        (cloud, alias, cfg)
        for cloud, section in (("aws", settings.aws), ("gcp", settings.gcp))
        for alias, cfg in section.cluster_configs.items()
    ]


@app.command("list")
def list_clusters() -> None:
    """List the clusters the registry defines."""
    rows = _all_clusters()
    if not rows:
        console.print(
            "[yellow]No clusters configured.[/yellow] Write a clusters.yaml, or run "
            "`climorc clusters discover --save` to build one from what is running."
        )
        raise typer.Exit(1)
    width = max(len(a) for _, a, _ in rows)
    for cloud, alias, cfg in rows:
        default = alias == (settings.aws if cloud == "aws" else settings.gcp).default_cluster
        where = cfg.get("zone") or cfg.get("compute_az") or cfg.get("region", "")
        bucket = cfg.get("gcs_bucket") or cfg.get("s3_bucket", "")
        source = "explicit" if "deployment_dir" in cfg else "derived"
        marker = "*" if default else " "
        console.print(
            f"{marker} [bold]{alias.ljust(width)}[/bold]  {cloud}  "
            f"{cfg.get('cluster_name', '?')}  {where}  {bucket}  [dim]{source}[/dim]"
        )
    console.print("\n[dim]* = the cloud's default cluster. 'derived' = rendered from the registry entry.[/dim]")


@app.command("show")
def show_cluster(
    alias: str = typer.Argument(..., help="Cluster alias"),
    cloud: str | None = typer.Option(None, "--cloud", help="aws or gcp (default: search both)"),
) -> None:
    """Show everything climorc derives for one cluster."""
    for candidate_cloud, candidate_alias, cfg in _all_clusters():
        if candidate_alias == alias and cloud in (None, candidate_cloud):
            console.print(yaml.safe_dump(cfg, sort_keys=False, width=10_000).rstrip())
            return
    console.print(f"[red]Unknown cluster '{alias}'.[/red] Try `climorc clusters list`.")
    raise typer.Exit(1)


@app.command("render")
def render_cluster(
    alias: str = typer.Argument(..., help="Cluster alias"),
    cloud: str | None = typer.Option(None, "--cloud", help="aws or gcp (default: search both)"),
) -> None:
    """Materialise a cluster's Terraform root and inventory, and print where they went.

    The same rendering ``cluster deploy`` does, stopped one step short of running
    anything — for reviewing a change to the registry before it reaches the cloud.
    """
    for candidate_cloud, candidate_alias, cfg in _all_clusters():
        if candidate_alias == alias and cloud in (None, candidate_cloud):
            if "deployment_dir" in cfg:
                console.print(f"[yellow]'{alias}' points at a maintained deployment dir; nothing to render.[/yellow]")
                raise typer.Exit(1)
            dep = render_deployment(cfg, prefix=settings.aws.prefix)
            inv = render_inventory(cfg)
            console.print(f"[green]deployment[/green] {dep}\n[green]inventory [/green] {inv}")
            return
    console.print(f"[red]Unknown cluster '{alias}'.[/red]")
    raise typer.Exit(1)


def _aws_running_partitions(name: str, region: str) -> dict:
    """A running cluster's queues as a `partitions:` mapping, or ``{}``.

    Read from the cluster's own ParallelCluster configuration (``describe-cluster``
    returns a presigned URL to it): the queues the cluster was built with are the only
    correct ones, and their names are pinned so a redeploy does not rename them. Any
    failure yields ``{}``, and the caller says so.
    """
    import urllib.request

    result = subprocess.run(
        [own_tool("pcluster"), "describe-cluster", "--cluster-name", name, "--region", region],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return ""
    try:
        url = json.loads(result.stdout)["clusterConfiguration"]["url"]
        with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310 -- an https URL from pcluster
            conf = yaml.safe_load(resp.read())
        out = {}
        for i, queue in enumerate(conf["Scheduling"]["SlurmQueues"]):
            resource = queue["ComputeResources"][0]
            opts: dict = {"type": str(resource["InstanceType"]), "max_nodes": int(resource["MaxCount"])}
            if resource.get("Name") != queue["Name"]:
                opts["compute_resource"] = resource["Name"]
            if i == 0:
                opts["default"] = True
            out[queue["Name"]] = opts
        return out
    except Exception:  # noqa: BLE001 -- a config we cannot read just means "ask the operator"
        return {}


def _discover_aws(region: str) -> dict:
    """Registry entries for the ParallelCluster clusters running in a region."""
    result = subprocess.run(
        [own_tool("pcluster"), "list-clusters", "--region", region],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return {}
    entries = {}
    for cluster in json.loads(result.stdout or "{}").get("clusters", []):
        name = cluster["clusterName"]
        # cesm-<code><z>[-dev] (or an older cesm-<code><z>-prod): the zone letter ends the
        # core, and the alias follows the naming rule (registry.default_alias).
        body = name.removeprefix("cesm-")
        dev = body.endswith("-dev")
        zone = f"{cluster['region']}{body.removesuffix('-dev').removesuffix('-prod')[-1]}"
        alias = registry.default_alias(zone, dev)
        entries[alias] = {"zone": zone, **({"dev": True} if dev else {})}
        if name != f"cesm-{alias}":
            entries[alias]["cluster_name"] = name  # a name off the convention, pinned
        partitions = _aws_running_partitions(name, cluster["region"])
        if partitions:
            entries[alias]["partitions"] = partitions
        else:
            console.print(
                f"[yellow]{name}: could not read its queues. Add `partitions:` "
                f"to the '{alias}' entry before using it.[/yellow]"
            )
    return entries


def _discover_gcp(project: str) -> dict:
    """Registry entries for the slurm-gcp controllers running in a project."""
    result = subprocess.run(
        [
            "gcloud",
            "compute",
            "instances",
            "list",
            "--project",
            project,
            "--filter=labels.slurm_instance_role=controller AND status=RUNNING",
            "--format=value(name,zone)",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return {}
    entries = {}
    for line in result.stdout.splitlines():
        instance, _, zone = line.partition("\t")
        # <cluster>-controller; the alias follows the naming rule (registry.default_alias)
        cluster = instance.removesuffix("-controller")
        dev = cluster.endswith("-dev")
        zone = zone.strip()
        alias = registry.default_alias(zone, dev)
        entries[alias] = {"zone": zone, **({"dev": True} if dev else {})}
        if cluster != f"cesm-{alias}":
            entries[alias]["cluster_name"] = cluster  # a name off the convention, pinned
    return entries


def registry_path() -> Path:
    """The registry file `clusters add --write` edits.

    The one climorc is actually reading: an explicit CLIMORC_CLUSTERS_FILE, else
    clusters.yaml at the config root, else the per-user config directory. Never the
    .example, nor climorc's own tree -- for an installed climorc that is
    site-packages, and in a checkout it would put someone's topology in version
    control by surprise.
    """
    override = os.environ.get("CLIMORC_CLUSTERS_FILE")
    return Path(override) if override else writable_root() / "clusters.yaml"


def _normalize_kwargs(cloud: str) -> dict:
    """What `registry.normalize` needs beyond the entry (and the naming scheme)."""
    if cloud == "aws":
        return {"prefix": settings.aws.prefix, "profile": settings.aws.default_profile}
    return {"prefix": settings.gcp.prefix, "project": settings.gcp.project or "project"}


def _has_clusters(data: dict) -> bool:
    return any(((data.get(c) or {}).get("clusters") or {}) for c in ("gcp", "aws"))


def _naming_for_add(data: dict) -> tuple[str, bool]:
    """(the scheme a new cluster is named under, whether `add` must write it).

    A registry with no clusters yet starts zonal; one that already has clusters keeps
    its scheme, absent meaning regional (see registry.NAMING_SCHEMES).
    """
    if "naming" in data or _has_clusters(data):
        return registry.naming_of(data), False
    return "zonal", True


def _newest_aws_image(region: str) -> str:
    """The newest CESM AMI this account built in ``region``, or ``""``.

    Written into the entry rather than looked up at deploy time: a ParallelCluster's
    AMI cannot change in place, so a newer image must be an explicit edit.
    """
    from climorc.aws.invoke_aws_cli import newest_cesm_ami
    from climorc.aws.query import make_aws_env

    try:
        return newest_cesm_ami(region, make_aws_env(settings.aws.default_profile, region))
    except Exception:  # noqa: BLE001 -- no image (or no access) just means "stock AMI"
        return ""


@app.command("remove")
def remove_cluster(
    alias: str = typer.Argument(..., help="Cluster alias"),
    cloud: str = typer.Option(None, "--cloud", help="gcp or aws (default: whichever has the alias)"),
) -> None:
    """Remove a cluster from the registry. It does not touch the cloud: destroy it first.

    If it was the default, the cloud's next cluster becomes the default.
    """
    target = registry_path()
    cloud = cloud or discovery.cloud_of(target, alias)
    new_default = discovery.remove_from_registry(target, cloud, alias)
    console.print(f"[green]Removed '{alias}' from {target}[/green]")
    if new_default is not None:
        console.print(f"Default {cloud} cluster is now: {new_default or '(none)'}")


@app.command("default")
def set_default_cluster(
    alias: str = typer.Argument(..., help="Cluster alias"),
    cloud: str = typer.Option(None, "--cloud", help="gcp or aws (default: whichever has the alias)"),
) -> None:
    """Make a cluster its cloud's default: commands without --cluster use it."""
    target = registry_path()
    cloud = cloud or discovery.cloud_of(target, alias)
    discovery.set_default(target, cloud, alias)
    console.print(f"[green]Default {cloud} cluster: {alias}[/green]")


_AWS_PLACE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d+[a-z]?$")  # eu-north-1, eu-north-1b
_GCP_PLACE = re.compile(r"^[a-z]+-[a-z]+\d+(-[a-z])?$")  # us-central1, us-central1-a


def _infer_cloud(place: str) -> str:
    """aws or gcp from a region or zone name: AWS puts a hyphen before the region number."""
    if _AWS_PLACE.match(place):
        return "aws"
    if _GCP_PLACE.match(place):
        return "gcp"
    raise ClimorcError(f"cannot tell which cloud '{place}' belongs to; pass --cloud")


def _offer(cloud: str, zone: str) -> tuple[list[str], list[str]]:
    """(partitions climorc would build in ``zone``, families offered but not buildable)."""
    if cloud == "gcp":
        from climorc.gcp.auth import get_gcp_project_id
        from climorc.gcp.invoke_gcp_cli import gcp_list_machine_types

        available = discovery.gcp_partitions_for_zone(gcp_list_machine_types(zone, get_gcp_project_id()))
        return discovery.gcp_buildable_partitions(available)
    from climorc.aws.invoke_aws_cli import aws_list_instance_type_offerings
    from climorc.aws.query import make_aws_env

    region = zone[:-1]
    # The configured profile, not just the ambient environment: without it the AWS CLI
    # finds no credentials on a machine that uses named profiles.
    offered = aws_list_instance_type_offerings(zone, region, make_aws_env(settings.aws.default_profile, region))
    parts = discovery.aws_compute_for_az(offered)
    return parts, [t for t in machines.AWS_FAMILIES if t in offered and t not in parts]


def _zones(cloud: str, region: str) -> list[str]:
    if cloud == "gcp":
        from climorc.gcp.auth import get_gcp_project_id
        from climorc.gcp.invoke_gcp_cli import gcp_list_zones

        return gcp_list_zones(region, get_gcp_project_id())
    from climorc.aws.invoke_aws_cli import aws_list_zones
    from climorc.aws.query import make_aws_env

    return aws_list_zones(region, make_aws_env(settings.aws.default_profile, region))


def _report(cloud: str, zone: str, parts: list[str], dropped: list[str]) -> None:
    if cloud == "aws":
        for name in machines.AWS_FAMILIES:
            if name in parts:
                mark = "[green]offered[/green]"
            elif name in dropped:
                mark = "[dim]offered; the family's largest size is used[/dim]"
            else:
                mark = "[dim]not offered[/dim]"
            console.print(f"  {name:<18} {machines.AWS_FAMILIES[name]['cores']:>3} cores  {mark}")
        return
    for name in machines.GCP_FAMILIES:
        if name in parts:
            mark = "[green]offered[/green]"
        elif name in dropped:
            mark = "[yellow]offered, but not buildable here[/yellow]"
        else:
            mark = "[dim]not offered[/dim]"
        console.print(f"  {name:<5} {machines.GCP_FAMILIES[name]['machine_type']:<20} {mark}")
    if dropped:
        console.print(
            f"\n[yellow]Note:[/yellow] {', '.join(dropped)} offered in {zone}, but no blueprint "
            f"template covers {'+'.join(sorted(set(parts) | set(dropped)))}."
        )
        console.print("[dim]Composing the largest set that builds. Widening the templates is #224.[/dim]")


def _family_order(cloud: str, names: list[str]) -> list[str]:
    """``names`` in climorc's own family order, which is stable; a cloud's answer is not."""
    known = list(machines.GCP_FAMILIES if cloud == "gcp" else machines.AWS_FAMILIES)
    return sorted(names, key=lambda n: known.index(n) if n in known else len(known))


def _compose(cloud: str, zone: str, parts: list[str], network: str | None = None) -> dict:
    return discovery.gcp_entry(zone, parts, network=network) if cloud == "gcp" else discovery.aws_entry(zone, parts)


def _clash_text(clashes: list[tuple[str, str, str]]) -> str:
    return "; ".join(f"{field} '{value}' is {other}'s" for field, value, other in clashes)


def _check_auth(cloud: str) -> None:
    if cloud == "gcp":
        from climorc.gcp.auth import check_gcp_authentication

        check_gcp_authentication()
    else:
        from climorc.aws.auth import check_aws_authentication

        check_aws_authentication(settings.aws.default_profile)


def _cloud_of_place(cloud: str | None, place: str) -> str:
    cloud = cloud or _infer_cloud(place)
    if cloud not in ("gcp", "aws"):
        raise ClimorcError(f"unknown cloud '{cloud}' (want: gcp, aws)")
    return cloud


@app.command("zones")
def zones(
    region: str = typer.Argument(..., help="Region, e.g. us-central1 or eu-north-1"),
    cloud: str | None = typer.Option(None, "--cloud", help="gcp or aws (default: from the region name)"),
) -> None:
    """List a region's zones: the HPC compute each offers, and whether it has room.

    An HPC cluster lives in one zone, so the zone is the choice to make. For each zone:
    the machine families offered, the partition set climorc can build from them, and
    whether a prod and a dev cluster there would be free or reuse a name an existing
    cluster already has. Pick one, then `climorc clusters add --zone <zone>`.
    """
    cloud = _cloud_of_place(cloud, region)
    _check_auth(cloud)
    found = _zones(cloud, region)
    if not found:
        raise ClimorcError(f"no zones found in {cloud} region '{region}'")
    data = registry_data()
    naming, _ = _naming_for_add(data)
    section = settings.aws if cloud == "aws" else settings.gcp
    existing = section.cluster_configs
    console.print(f"[bold]Zones in {region}[/bold] [dim]({cloud}, naming: {naming})[/dim]")
    for zone in sorted(found):
        parts, dropped = _offer(cloud, zone)
        offered = _family_order(cloud, [*parts, *dropped] if cloud == "gcp" else parts)
        console.print(f"\n  [cyan]{zone}[/cyan]")
        console.print(f"    offers   {', '.join(offered) or '[dim]no HPC family climorc knows[/dim]'}")
        if cloud == "gcp" and dropped:
            built = "+".join(parts) if parts else "nothing"
            console.print(f"    builds   {built} [dim](no blueprint template wires {'+'.join(offered)}; #224)[/dim]")
        if not parts:
            continue
        for dev in (False, True):
            alias = registry.default_alias(zone, dev)
            cfg = registry.normalize(
                cloud, alias, _compose(cloud, zone, parts), naming=naming, **_normalize_kwargs(cloud)
            )
            clashes = registry.name_clashes(cloud, cfg, existing)
            tier = "dev " if dev else "prod"
            state = f"[yellow]taken[/yellow] [dim]({_clash_text(clashes)})[/dim]" if clashes else "[green]free[/green]"
            console.print(f"    {tier}     {state}  [dim]{cfg['cluster_name']}[/dim]")
    console.print("\n[dim]Then: climorc clusters add --zone <zone> [--dev] --write[/dim]")


@app.command("add")
def add(
    alias: str | None = typer.Argument(None, help="Alias (default: <code><zone-letter>[-dev], e.g. usc1a)"),
    zone: str = typer.Option(..., "--zone", "-z", help="Zone (GCP) or availability zone (AWS); see `clusters zones`"),
    cloud: str | None = typer.Option(None, "--cloud", help="gcp or aws (default: from the zone name)"),
    network: str | None = typer.Option(None, "--network", help="GCP VPC name (default: derived)"),
    dev: bool = typer.Option(False, "--dev", help="A dev cluster: small node ceilings, -dev names"),
    partitions: str = typer.Option("", "--partitions", help="Comma list (default: what the zone offers)"),
    nodes: int | None = typer.Option(None, "--nodes", min=1, help="Node ceiling for every partition"),
    controller: str = typer.Option("", "--controller", help="Controller / head-node machine type"),
    lustre_size: int | None = typer.Option(None, "--lustre-size", min=1, help="Lustre size in GiB"),
    accounting: bool = typer.Option(
        True,
        "--accounting/--no-accounting",
        help="AWS: Slurm accounting (an RDS database, ~$15/month while the cluster exists). "
        "GCP always has it, on the controller.",
    ),
    make_default: bool = typer.Option(False, "--default", help="Make it the cloud's default cluster"),
    write: bool = typer.Option(False, "--write", help="Write the entry into the registry"),
) -> None:
    """Compose a cluster entry from what a zone offers.

    An HPC cluster lives in one zone (its nodes, interconnect and Lustre are zonal), so
    the zone is required; `climorc clusters zones <region>` shows what each zone of a
    region offers. Asks the cloud which compute the zone has, keeps the families climorc
    knows how to wire, and prints (or writes) the entry. Resolution happens once, here
    -- what gets written down is what gets rendered. The first cluster of a cloud becomes
    its default.

    A zone holds one prod cluster (where jobs run) and one dev cluster (where
    configurations and cluster changes are tried first).

    \b
      climorc clusters zones us-central1                   # choose a zone
      climorc clusters add --zone us-central1-a --write    # alias usc1a
      climorc clusters add --zone eu-north-1b --dev --write
    """
    cloud = _cloud_of_place(cloud, zone)
    _check_auth(cloud)

    dev = dev or bool(alias and alias.endswith("-dev"))
    parts, dropped = _offer(cloud, zone)
    if not parts:
        offered = ", ".join(_family_order(cloud, dropped)) if cloud == "gcp" and dropped else "nothing climorc knows"
        raise ClimorcError(
            f"no partition set climorc can build in {zone} (it offers: {offered}). "
            f"See `climorc clusters zones {zone.rsplit('-', 1)[0] if cloud == 'gcp' else zone[:-1]}`."
        )
    _report(cloud, zone, parts, dropped)
    entry = _compose(cloud, zone, parts, network)
    alias = alias or registry.default_alias(zone, dev)

    if partitions:
        wanted = [p.strip() for p in partitions.split(",") if p.strip()]
        entry["partitions"] = {p: ({"default": True} if i == 0 else {}) for i, p in enumerate(wanted)}
    if dev and not alias.endswith("-dev"):
        entry["dev"] = True
    if nodes and cloud == "aws":
        entry["nodes"] = nodes
    elif nodes:
        entry["nodes"] = dict.fromkeys(entry["partitions"], nodes)
    if controller:
        entry["controller"] = controller
    if lustre_size:
        entry["lustre_size"] = lustre_size
    # Job history (cost per job, steps, node events) comes from Slurm accounting.
    # GCP keeps it on the controller; AWS needs a database, created and destroyed
    # with the cluster. Written into the entry rather than made a renderer default,
    # so an existing cluster never gains it (which stops its compute fleet) unasked.
    if cloud == "aws" and accounting:
        entry["accounting"] = True
    if cloud == "aws" and "image" not in entry:
        ami = _newest_aws_image(zone[:-1])
        if ami:
            entry["image"] = ami

    data = registry_data()
    naming, write_naming = _naming_for_add(data)
    # Validate before printing or writing: what `add` composes must render.
    cfg = registry.normalize(cloud, alias, dict(entry), naming=naming, **_normalize_kwargs(cloud))
    section = settings.aws if cloud == "aws" else settings.gcp
    clashes = registry.name_clashes(cloud, cfg, section.cluster_configs)
    if clashes:
        tier = "dev" if cfg["dev"] else "prod"
        hint = (
            "Under `naming: regional` the bucket and VPC carry only the region, so a region "
            "holds one cluster per tier; `climorc clusters pin-names --write` switches to "
            "zonal names without renaming anything that exists."
            if naming == "regional"
            else "A zone holds one prod and one dev cluster: use that one, pick another zone, "
            f"or {'drop' if cfg['dev'] else 'add'} --dev."
        )
        raise ClimorcError(f"a {tier} cluster '{alias}' in {zone} would reuse names: {_clash_text(clashes)}. {hint}")

    console.print()
    console.print(yaml.safe_dump({cloud: {"clusters": {alias: entry}}}, sort_keys=False).rstrip())
    console.print(
        f"[dim]cluster name: {cfg['cluster_name']}, bucket: {cfg.get('gcs_bucket') or cfg.get('s3_bucket')}[/dim]"
    )

    if not write:
        console.print("\n[dim]Re-run with --write to add this to your registry.[/dim]")
        return
    target = registry_path()
    discovery.add_to_registry(target, cloud, alias, entry, naming="zonal" if write_naming else None)
    if make_default:
        discovery.set_default(target, cloud, alias)
    console.print(f"\n[green]Added '{alias}' to {target}[/green]")
    console.print(f"[dim]Review it, then: climorc {cloud} cluster deploy {alias}[/dim]")


@app.command("pin-names")
def pin_names(
    write: bool = typer.Option(False, "--write", help="Write the pins and `naming: zonal` into the registry"),
) -> None:
    """Move a registry to zonal names without renaming anything that exists.

    Before 0.4.0 a cluster's bucket and VPC were named after its region and its Lustre
    and AWS project after its tier alone, so a region held one cluster per tier. Zonal
    names carry the zone. This writes each existing cluster's current names into its
    entry (only those that would otherwise change) and sets `naming: zonal`: existing
    clusters render exactly as before, and new ones get zonal names.
    """
    data = registry_data()
    if registry.naming_of(data) == "zonal":
        console.print("[green]This registry already uses zonal names.[/green]")
        return
    kwargs = {c: _normalize_kwargs(c) for c in ("gcp", "aws")}
    pins = registry.pin_names(data, kwargs)
    if pins:
        console.print(yaml.safe_dump({c: {"clusters": a} for c, a in pins.items()}, sort_keys=False).rstrip())
    else:
        console.print("[dim]No cluster needs a pin.[/dim]")
    console.print("naming: zonal")
    if not write:
        console.print("\n[dim]Re-run with --write to apply this to your registry.[/dim]")
        return
    target = registry_path()
    discovery.apply_pins(target, pins)
    console.print(
        f"\n[green]Pinned {sum(len(a) for a in pins.values())} cluster(s); {target} now uses zonal names.[/green]"
    )


@app.command("discover")
def discover(
    save: bool = typer.Option(False, "--save", help="Write to your config root (default: ~/.config/climorc)"),
    region: list[str] = typer.Option([], "--region", help="Extra AWS region to search"),
) -> None:
    """Build a registry from the clusters that are actually running.

    Enough to *use* a cluster — the scientist's case. Bucket names are derived from
    the naming convention, so an org that renamed a bucket by hand should check the
    output before saving it.
    """
    # No registry yet is the normal case here, so fall back to the AWS CLI's own region
    # variables before giving up on AWS; --region adds more.
    aws_regions = {
        r
        for r in (
            settings.aws.default_region,
            os.environ.get("AWS_REGION"),
            os.environ.get("AWS_DEFAULT_REGION"),
            *region,
        )
        if r
    }
    aws_entries: dict = {}
    for aws_region in sorted(aws_regions):
        aws_entries.update(_discover_aws(aws_region))
    project = settings.gcp.project
    gcp_entries = _discover_gcp(project) if project else {}

    if not aws_entries and not gcp_entries:
        console.print("[red]No clusters found.[/red] Check your credentials (`climorc doctor`).")
        raise typer.Exit(1)

    found: dict = {"prefix": settings.aws.prefix}
    if aws_entries:
        found["aws"] = {"default_cluster": sorted(aws_entries)[0], "clusters": dict(sorted(aws_entries.items()))}
    if gcp_entries:
        found["gcp"] = {
            "project": project,
            "default_cluster": sorted(gcp_entries)[0],
            "clusters": dict(sorted(gcp_entries.items())),
        }
    body = yaml.safe_dump(found, sort_keys=False, width=10_000)

    if not save:
        console.print(body.rstrip())
        console.print(f"\n[dim]Review, then re-run with --save to write it to {writable_root()}.[/dim]")
        return
    target = writable_root() / "clusters.yaml"
    if target.exists():
        typer.confirm(f"{target} exists. Overwrite?", abort=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# Discovered by `climorc clusters discover`. Buckets follow the naming convention.\n{body}")
    anywhere = " — climorc now works from any directory." if target.parent == user_config_dir() else ""
    console.print(f"[green]Wrote {target}[/green]{anywhere}")
