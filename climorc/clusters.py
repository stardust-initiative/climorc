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
from climorc.config import settings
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
    """What `registry.normalize` needs beyond the entry, from the current settings."""
    if cloud == "aws":
        return {"prefix": settings.aws.prefix, "profile": settings.aws.default_profile}
    return {"prefix": settings.gcp.prefix, "project": settings.gcp.project or "project"}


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


def _score(cloud: str, parts: list[str]) -> tuple:
    """How good a zone's partition set is: more partitions, then more cores per node."""
    if cloud == "gcp":
        return (len(parts), sum(machines.GCP_FAMILIES[p]["cores"] for p in parts))
    return (len(parts), sum(machines.AWS_FAMILIES[t]["cores"] for t in parts))


def _taken_zones(cloud: str, dev: bool) -> dict[str, str]:
    """Zone -> alias of the clusters of this tier already in the registry."""
    section = settings.aws if cloud == "aws" else settings.gcp
    return {
        c.get("zone") or c.get("compute_az"): a for a, c in section.cluster_configs.items() if bool(c.get("dev")) == dev
    }


def _pick_zone(cloud: str, region: str, dev: bool = False) -> tuple[str, list[str], list[str]]:
    """The zone in ``region`` that offers the best partition set climorc can build.

    A zone that already has a cluster of this tier is skipped: names, state and buckets
    derive from zone + tier, so there is room for one.
    """
    taken = _taken_zones(cloud, dev)
    zones = _zones(cloud, region)
    if not zones:
        raise ClimorcError(f"no zones found in {cloud} region '{region}'")
    console.print(f"[bold]Zones in {region}[/bold]")
    best = None
    for zone in sorted(zones):
        if zone in taken:
            console.print(f"  {zone:<18} [dim]has '{taken[zone]}' already[/dim]")
            continue
        parts, dropped = _offer(cloud, zone)
        console.print(f"  {zone:<18} {', '.join(parts) or '[dim]nothing climorc can build[/dim]'}")
        if parts and (best is None or _score(cloud, parts) > _score(cloud, best[1])):
            best = (zone, parts, dropped)
    if best is None:
        raise ClimorcError(f"no free zone in {region} offers compute climorc can build")
    console.print(f"Picked [cyan]{best[0]}[/cyan]\n")
    return best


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


@app.command("add")
def add(
    alias: str | None = typer.Argument(None, help="Alias (default: <code><zone-letter>[-dev], e.g. usc1a)"),
    zone: str | None = typer.Option(None, "--zone", "-z", help="Zone (GCP) or availability zone (AWS)"),
    region: str | None = typer.Option(None, "--region", "-r", help="Pick the region's best zone instead of --zone"),
    cloud: str | None = typer.Option(None, "--cloud", help="gcp or aws (default: from the zone/region name)"),
    network: str | None = typer.Option(None, "--network", help="GCP VPC name (default: derived)"),
    dev: bool = typer.Option(False, "--dev", help="A dev cluster: small node ceilings, -dev names"),
    partitions: str = typer.Option("", "--partitions", help="Comma list (default: what the zone offers)"),
    nodes: int | None = typer.Option(None, "--nodes", min=1, help="Node ceiling for every partition"),
    controller: str = typer.Option("", "--controller", help="Controller / head-node machine type"),
    lustre_size: int | None = typer.Option(None, "--lustre-size", min=1, help="Lustre size in GiB"),
    make_default: bool = typer.Option(False, "--default", help="Make it the cloud's default cluster"),
    write: bool = typer.Option(False, "--write", help="Write the entry into the registry"),
) -> None:
    """Compose a cluster entry from what a zone (or the best zone of a region) offers.

    Asks the cloud which compute it can give you, keeps the families climorc knows how
    to wire, and prints (or writes) the entry. Resolution happens once, here -- what
    gets written down is what gets rendered, so a blueprint cannot change shape later
    because a cloud added a machine family. The first cluster of a cloud becomes its
    default.

    \b
      climorc clusters add --region us-central1 --write        # alias usc1<zone-letter>
      climorc clusters add --region eu-north-1 --dev --write   # an AWS dev cluster
      climorc clusters add mine -z us-central1-a --write
    """
    if bool(zone) == bool(region):
        raise typer.BadParameter("pass --zone or --region (one of them)")
    cloud = cloud or _infer_cloud(zone or region)
    if cloud not in ("gcp", "aws"):
        raise ClimorcError(f"unknown cloud '{cloud}' (want: gcp, aws)")
    if cloud == "gcp":
        from climorc.gcp.auth import check_gcp_authentication

        check_gcp_authentication()
    else:
        from climorc.aws.auth import check_aws_authentication

        check_aws_authentication(settings.aws.default_profile)

    dev = dev or bool(alias and alias.endswith("-dev"))
    if region:
        zone, parts, dropped = _pick_zone(cloud, region, dev)
    else:
        parts, dropped = _offer(cloud, zone)
        if not parts:
            raise ClimorcError(f"no compute climorc can build is offered in {zone}")
    _report(cloud, zone, parts, dropped)
    entry = discovery.gcp_entry(zone, parts, network=network) if cloud == "gcp" else discovery.aws_entry(zone, parts)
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
    if cloud == "aws" and "image" not in entry:
        ami = _newest_aws_image(zone[:-1])
        if ami:
            entry["image"] = ami
    # Validate before printing or writing: what `add` composes must render.
    cfg = registry.normalize(cloud, alias, dict(entry), **_normalize_kwargs(cloud))
    section = settings.aws if cloud == "aws" else settings.gcp
    taken = {c["cluster_name"]: a for a, c in section.cluster_configs.items()}
    if cfg["cluster_name"] in taken:
        # Names, state keys, buckets and networks all derive from zone + tier, so a
        # second cluster there would collide on every one of them, not just the name.
        tier, flip = ("dev", "drop") if cfg["dev"] else ("prod", "add")
        raise ClimorcError(
            f"'{taken[cfg['cluster_name']]}' is already the {tier} cluster in {zone} "
            f"({cfg['cluster_name']}); climorc derives one cluster per zone and tier. "
            f"Use it, pick another zone, or {flip} --dev."
        )

    console.print()
    console.print(yaml.safe_dump({cloud: {"clusters": {alias: entry}}}, sort_keys=False).rstrip())
    console.print(f"[dim]cluster name: {cfg['cluster_name']}[/dim]")

    if not write:
        console.print("\n[dim]Re-run with --write to add this to your registry.[/dim]")
        return
    target = registry_path()
    discovery.add_to_registry(target, cloud, alias, entry)
    if make_default:
        discovery.set_default(target, cloud, alias)
    console.print(f"\n[green]Added '{alias}' to {target}[/green]")
    console.print(f"[dim]Review it, then: climorc {cloud} cluster deploy {alias}[/dim]")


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
