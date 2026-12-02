"""GCP CESM cluster commands: ssh, status, suggest-tasks, download, upload."""

import os
from subprocess import TimeoutExpired

import typer

from climorc import registry
from climorc.common.cesm import print_suggest_tasks
from climorc.exceptions import ClimorcError
from climorc.gcp import (
    get_cluster_config,
)
from climorc.gcp.auth import check_gcp_authentication, get_gcp_project_id
from climorc.gcp.invoke_gcp_cli import (
    gcp_find_cluster_controller,
    gcp_list_cluster_instances,
    gcp_list_lustre_instances,
)
from climorc.gcp.invoke_ssh import (
    gcp_iap_scp_download,
    gcp_iap_scp_upload,
    gcp_iap_ssh,
    gcp_iap_ssh_command,
)
from climorc.utils.console import console

app = typer.Typer(help="CESM model management commands (GCP)")


@app.command("ssh")
def gcp_cesm_ssh(
    command: list[str] | None = typer.Argument(None, help="Command to run remotely (omit for a shell)"),
    zone: str | None = typer.Option(None, "--zone", "-z", help="GCP zone (overrides cluster default)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias or cluster name"),
) -> None:
    """SSH into the GCP Cluster Toolkit controller via IAP tunnel.

    With no COMMAND this opens an interactive shell. With one it runs there and
    exits with the remote status, so it composes in scripts.

    \b
      climorc gcp cesm ssh squeue
      climorc gcp cesm ssh -- squeue -u "$USER"    # -- to pass remote flags
      climorc gcp cesm ssh -c usc1 'sinfo -s'
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    cfg = get_cluster_config(cluster)

    cluster_name = cfg["cluster_name"]
    console.print(f"[blue]Finding controller for cluster '{cluster_name}'...[/blue]")
    try:
        controller_info = gcp_find_cluster_controller(cluster_name, project_id)
        if not controller_info:
            console.print(f"[red]Controller not found for cluster: {cluster_name}[/red]")
            console.print("[yellow]Make sure the cluster is deployed.[/yellow]")
            raise typer.Exit(1)

        controller_node, _ = controller_info
        resolved_zone = zone or cfg["zone"]
        # Space-joined, like ssh itself: the remote shell re-parses the result, so
        # `ssh 'a; b'` and `ssh -- squeue -u me` both mean what they look like.
        remote = " ".join(command) if command else None
        if remote:
            console.print(f"[blue]Running on {controller_node} via IAP tunnel: {remote}[/blue]")
        else:
            console.print(f"[blue]Connecting to {controller_node} via IAP tunnel...[/blue]")
        rc = gcp_iap_ssh(controller_node, resolved_zone, project_id, remote)
        # Only a remote command has a status worth propagating; an interactive
        # session raises on failure to connect and otherwise always "succeeds".
        if remote and rc:
            raise typer.Exit(rc)
    except ClimorcError as e:
        console.print(f"[red]Error connecting to controller: {e}[/red]")
        raise typer.Exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]SSH connection interrupted by user.[/yellow]")


@app.command("status")
def gcp_cesm_status(
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias"),
) -> None:
    """Show status of a GCP Cluster Toolkit cluster and running jobs."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    cfg = get_cluster_config(cluster)
    cluster_name = cfg["cluster_name"]
    cluster_zone = cfg["zone"]

    console.print(f"[blue]Getting status for cluster '{cluster_name}'...[/blue]")

    try:
        console.print("\n[bold]Cluster Instances:[/bold]")
        instances_output = gcp_list_cluster_instances(cluster_name, project_id)
        if instances_output.strip():
            console.print(instances_output, soft_wrap=True)
        else:
            console.print("  [dim]No cluster instances found[/dim]")

        console.print("\n[bold]SLURM Jobs:[/bold]")
        controller_info = gcp_find_cluster_controller(cluster_name, project_id)

        if controller_info:
            controller_node, controller_zone = controller_info

            try:
                job_result = gcp_iap_ssh_command(
                    controller_node,
                    controller_zone,
                    project_id,
                    "squeue --format='%.18i %.9P %.30j %.8u %.8T %.10M %.9l %.6D %R'"
                    " 2>/dev/null || echo 'No jobs running'",
                    timeout=60,
                )
                if job_result.returncode == 0:
                    output = job_result.stdout.strip()
                    if output and "No jobs running" not in output:
                        lines = output.strip().split("\n")
                        if len(lines) > 1:
                            console.print(output)
                        else:
                            console.print("  [dim]No jobs currently running[/dim]")
                    else:
                        console.print("  [dim]No jobs currently running[/dim]")
                else:
                    console.print("  [yellow]Could not retrieve job status[/yellow]")
            except TimeoutExpired:
                console.print("  [yellow]Timeout connecting to controller[/yellow]")
        else:
            console.print("  [dim]Controller not found - cluster may not be running[/dim]")

        console.print("\n[bold]Shared Storage (Managed Lustre):[/bold]")
        lustre_output = gcp_list_lustre_instances(cluster_zone, project_id, cluster_name)
        if lustre_output.strip():
            console.print(lustre_output, soft_wrap=True)
        else:
            console.print("  [dim]No Managed Lustre instances found[/dim]")

    except ClimorcError as e:
        console.print(f"[red]Error getting cluster status: {e}[/red]")
        raise typer.Exit(1)


@app.command("suggest-tasks")
def gcp_cesm_suggest_tasks(
    compset: str = typer.Argument(..., help="CESM compset (e.g., B1850, FHIST, I2000Clm50Sp)"),
    resolution: str = typer.Argument(..., help="Grid resolution (e.g., f19_g17, f09_g17, f45_g37)"),
    nodes: int | None = typer.Option(None, "--nodes", "-n", help="Number of nodes to use (overrides recommendation)"),
    tasks_per_node: int | None = typer.Option(
        None, "--tasks-per-node", help="Tasks per node (default: auto from cluster config)"
    ),
    cluster: str | None = typer.Option(
        None, "--cluster", "-c", help="Cluster alias (determines default tasks-per-node)"
    ),
    partition: str | None = typer.Option(
        None, "--partition", "-p", help="Target partition (default: the cluster's default partition)"
    ),
    show_xmlchange: bool = typer.Option(True, "--xmlchange/--no-xmlchange", help="Show xmlchange commands"),
) -> None:
    """Suggest NTASKS configuration for a CESM run on GCP Cluster Toolkit.

    Provides recommendations for processor layout based on the compset type
    (B=coupled, F=atm-only, I=land-only, etc.) and grid resolution.

    Counts are **physical cores**, which is one MPI rank each:
      - h4d: h4d-standard-192, 192 cores, AMD. The -march=znver3 build's home.
      - h3:  h3-standard-88, 88 cores, Intel — the AMD build SIGILLs here, so it
        needs an Intel-targeted rebuild (issue #91).
      - c2d: c2d-highcpu-112, 112 vCPUs but **56 cores** (SMT on).

    Pass --partition to size for a partition other than the cluster's default;
    without it the numbers describe the default partition only, which is wrong the
    moment you intend to submit elsewhere (issue #225).

    Examples:
        climorc gcp cesm suggest-tasks B1850 f19_g17
        climorc gcp cesm suggest-tasks FHIST f09_g17 --nodes 4
        climorc gcp cesm suggest-tasks B1850 f19_g17 -p h3     # 88 cores/node
        climorc gcp cesm suggest-tasks B1850 f19_g17 -p c2d    # 56 cores/node
        climorc gcp cesm suggest-tasks B1850 f19_g17 -c usc1   # use US cluster defaults
    """
    cfg = get_cluster_config(cluster)

    # An explicit-schema entry carries no partition list, so only validate when the
    # registry actually knows one -- an operator-maintained root is still free to
    # have partitions climorc cannot see.
    known = cfg.get("partitions")
    if partition and known and partition not in known:
        raise ClimorcError(f"cluster '{cfg['alias']}' has no '{partition}' partition (have: {', '.join(known)})")
    target = partition or cfg.get("default_partition")

    # --tasks-per-node wins outright; then the target partition; then the cluster's
    # derived value. Deriving from the *target* rather than the default is the fix:
    # asking about h3 used to hand back h4d's 192 and fail at submit with
    # "CPU count per node can not be satisfied".
    effective_tpn = tasks_per_node or registry.TASKS_PER_NODE.get(target) or cfg["tasks_per_node"]

    # Core counts are not identities: H4D and C4D both have 192 physical cores.
    # Prefer the selected/default partition when its count matches. An explicit
    # count with no matching target is identifiable only if the match is unique.
    if partition or registry.TASKS_PER_NODE.get(target) == effective_tpn:
        machine = registry.MACHINE_TYPES.get(target, "custom")
    else:
        matches = [p for p, n in registry.TASKS_PER_NODE.items() if n == effective_tpn]
        machine = registry.MACHINE_TYPES[matches[0]] if len(matches) == 1 else "custom"
    print_suggest_tasks(
        compset=compset,
        resolution=resolution,
        nodes=nodes,
        tasks_per_node=effective_tpn,
        show_xmlchange=show_xmlchange,
        platform_label="GCP Cluster Toolkit",
        machine_label=machine,
    )


@app.command("download")
def gcp_cesm_download(
    remote_path: str = typer.Argument(..., help="Path on the cluster controller"),
    local_path: str | None = typer.Argument(None, help="Local destination (defaults to current dir)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias"),
) -> None:
    """Download a file or directory from the cluster controller."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    cfg = get_cluster_config(cluster)

    controller_info = gcp_find_cluster_controller(cfg["cluster_name"], project_id)
    if not controller_info:
        console.print("[red]Controller not found. Is the cluster deployed?[/red]")
        raise typer.Exit(1)

    controller_node, controller_zone = controller_info
    if not local_path:
        local_path = os.path.basename(remote_path)

    console.print(f"[blue]Downloading from '{controller_node}': {remote_path} -> {local_path}[/blue]")
    try:
        gcp_iap_scp_download(controller_node, remote_path, local_path, controller_zone, project_id)
        console.print(f"[green]✓ Downloaded successfully to '{local_path}'[/green]")
    except ClimorcError as e:
        console.print(f"[red]Error downloading: {e}[/red]")
        if not remote_path.startswith("/"):
            console.print(
                f"[yellow]'{remote_path}' is relative, so it resolved against the controller's "
                "home directory. Pass an absolute path (uploads default to /tmp/).[/yellow]"
            )
        raise typer.Exit(1)


@app.command("upload")
def gcp_cesm_upload(
    local_path: str = typer.Argument(..., help="Local file or directory to upload"),
    remote_path: str | None = typer.Argument(None, help="Destination path on the controller"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias"),
) -> None:
    """Upload a file or directory to the cluster controller."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    cfg = get_cluster_config(cluster)

    if not os.path.exists(local_path):
        console.print(f"[red]Local path '{local_path}' does not exist[/red]")
        raise typer.Exit(1)

    controller_info = gcp_find_cluster_controller(cfg["cluster_name"], project_id)
    if not controller_info:
        console.print("[red]Controller not found. Is the cluster deployed?[/red]")
        raise typer.Exit(1)

    controller_node, controller_zone = controller_info
    dest = remote_path or "/tmp/"
    # The full landing path, so the round-trip is copy-pasteable: `download` runs
    # over scp, where a relative path resolves against the controller's home
    # directory, not the /tmp default used here.
    landed = dest if remote_path else f"/tmp/{os.path.basename(local_path.rstrip('/'))}"

    console.print(f"[blue]Uploading to '{controller_node}': {local_path} -> {dest}[/blue]")
    try:
        gcp_iap_scp_upload(local_path, controller_node, dest, controller_zone, project_id)
        console.print(f"[green]✓ Uploaded successfully to '{landed}'[/green]")
    except ClimorcError as e:
        console.print(f"[red]Error uploading: {e}[/red]")
        raise typer.Exit(1)
