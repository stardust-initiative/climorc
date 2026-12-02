"""AWS CESM commands: ssh, status, suggest-tasks, download, upload."""

from subprocess import TimeoutExpired

import typer

from climorc.aws import (
    AWS_DEFAULT_PROFILE,
    AWS_DEFAULT_SSH_USER,
    get_cluster_config,
)
from climorc.aws.auth import check_aws_authentication
from climorc.aws.invoke_aws_cli import describe_pcluster
from climorc.aws.invoke_ssh import (
    ssm_ssh_remote_command,
    ssm_start_session,
)
from climorc.aws.query import (
    get_parallelcluster_head_node_instance_id,
    make_aws_env,
)
from climorc.aws.ssh import check_ssm_plugin_installed
from climorc.common.cesm import print_suggest_tasks
from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.utils.console import console

app = typer.Typer(help="CESM model management commands (AWS)")


def _resolve_cluster(cluster: str | None) -> dict:
    """Resolve cluster alias to config dict."""
    return get_cluster_config(cluster)


@app.command("ssh")
def aws_cesm_ssh(
    command: list[str] | None = typer.Argument(None, help="Command to run remotely (omit for a shell)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias or cluster name"),
    cluster_name: str | None = typer.Option(None, help="Name of the ParallelCluster (overrides --cluster)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """SSH into the AWS ParallelCluster head node via SSM Session Manager.

    With no COMMAND this opens an interactive session. With one it runs there and
    exits with the remote status, so it composes in scripts.

    \b
      climorc aws cesm ssh squeue
      climorc aws cesm ssh -- squeue -u "$USER"    # -- to pass remote flags
      climorc aws cesm ssh -c eun1-dev 'sinfo -s'

    A COMMAND runs over the SSM ssh proxy as the CESM user (the interactive
    session lands as ssm-user), so it sees the normal environment.
    """
    check_aws_authentication(profile)

    cfg = _resolve_cluster(cluster)
    resolved_cluster_name = cluster_name or cfg["cluster_name"]
    resolved_region = region or cfg["region"]

    user = AWS_DEFAULT_SSH_USER

    if not check_ssm_plugin_installed():
        console.print("[red]Error: AWS SSM Session Manager plugin is not installed.[/red]")
        console.print(
            "[yellow]Install it from: https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html[/yellow]"
        )
        raise typer.Exit(1)

    console.print(f"[blue]Getting head node instance ID for cluster '{resolved_cluster_name}'...[/blue]")
    instance_id = get_parallelcluster_head_node_instance_id(resolved_cluster_name, resolved_region, profile)
    if not instance_id:
        console.print(f"[red]Error: Could not get head node instance ID for cluster '{resolved_cluster_name}'[/red]")
        console.print("[yellow]Make sure the cluster exists and is running.[/yellow]")
        raise typer.Exit(1)

    # Space-joined, like ssh itself: the remote shell re-parses the result, so
    # `ssh 'a; b'` and `ssh -- squeue -u me` both mean what they look like.
    remote = " ".join(command) if command else None
    if remote:
        console.print(f"[blue]Running on head node {instance_id} via SSM: {remote}[/blue]")
    else:
        console.print(f"[blue]Connecting to head node {instance_id} via SSM...[/blue]")
        console.print(f"[dim]Tip: Run 'sudo su - {user}' then 'cd {settings.paths.cesm_install_path}'[/dim]")

    try:
        if remote:
            # Over the SSM ssh proxy (as `cesm status` does), not an SSM session:
            # that needs a TTY. This also lands as the CESM user rather than
            # ssm-user, so the command sees the normal environment.
            result = ssm_ssh_remote_command(instance_id, user, remote, resolved_region, profile, capture=False)
            if result.returncode:
                raise typer.Exit(result.returncode)
        else:
            ssm_start_session(instance_id, resolved_region, profile)
    except ClimorcError as e:
        console.print(f"[red]Error connecting to head node: {e}[/red]")
        console.print("[yellow]Make sure the cluster exists and is running.[/yellow]")
        raise typer.Exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]SSM session interrupted by user.[/yellow]")


@app.command("status")
def aws_cesm_status(
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    cluster_name: str | None = typer.Option(None, help="Name of the ParallelCluster (overrides --cluster)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Show status of the AWS ParallelCluster and running jobs.

    Uses SSM Session Manager to query SLURM.
    """
    check_aws_authentication(profile)

    cfg = _resolve_cluster(cluster)
    resolved_cluster_name = cluster_name or cfg["cluster_name"]
    resolved_region = region or cfg["region"]

    console.print(f"[blue]Getting status for cluster '{resolved_cluster_name}'...[/blue]")

    try:
        env = make_aws_env(profile, resolved_region)

        cluster_info = describe_pcluster(resolved_cluster_name, resolved_region, env)

        console.print(f"\n[bold]Cluster: {resolved_cluster_name}[/bold]")
        console.print(f"  Status: {cluster_info.get('clusterStatus', 'Unknown')}")

        head_node = cluster_info.get("headNode", {})
        instance_id = head_node.get("instanceId") if head_node else None
        head_node_ip = head_node.get("publicIpAddress") if head_node else None

        if head_node:
            console.print(f"  Head Node IP: {head_node_ip or 'N/A'}")
            console.print(f"  Head Node State: {head_node.get('state', 'N/A')}")

        console.print(f"  Region: {cluster_info.get('region', 'N/A')}")
        console.print(f"  Version: {cluster_info.get('version', 'N/A')}")

        if head_node.get("state") == "running":
            console.print("\n[bold]SLURM Jobs:[/bold]")

            squeue_cmd = (
                "export PATH=$PATH:/opt/slurm/bin"
                " && squeue --format='%.18i %.9P %.30j %.8u %.8T %.10M %.9l %.6D %R'"
                " 2>/dev/null || echo 'No jobs running'"
            )

            if not check_ssm_plugin_installed():
                console.print("  [yellow]SSM plugin not installed.[/yellow]")
            elif not instance_id:
                console.print("  [yellow]Head node instance ID not available[/yellow]")
            else:
                try:
                    job_result = ssm_ssh_remote_command(
                        instance_id, AWS_DEFAULT_SSH_USER, squeue_cmd, resolved_region, profile, timeout=60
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
                    console.print("  [yellow]Timeout connecting to head node via SSM[/yellow]")
                except Exception as e:
                    console.print(f"  [yellow]Could not retrieve job status: {e}[/yellow]")

    except ClimorcError as e:
        console.print(f"[red]Error getting cluster status: {e}[/red]")
        if "does not exist" in str(e):
            console.print(f"[yellow]Cluster '{resolved_cluster_name}' does not exist.[/yellow]")
        raise typer.Exit(1)


@app.command("suggest-tasks")
def aws_cesm_suggest_tasks(
    compset: str = typer.Argument(..., help="CESM compset (e.g., B1850, FHIST, I2000Clm50Sp)"),
    resolution: str = typer.Argument(..., help="Grid resolution (e.g., f19_g17, f09_g17, f45_g37)"),
    nodes: int | None = typer.Option(None, "--nodes", "-n", help="Number of nodes to use (overrides recommendation)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    tasks_per_node: int | None = typer.Option(
        None, "--tasks-per-node", help="Tasks per node (overrides cluster default)"
    ),
    show_xmlchange: bool = typer.Option(True, "--xmlchange/--no-xmlchange", help="Show xmlchange commands"),
) -> None:
    """Suggest NTASKS configuration for a CESM run based on compset and resolution.

    Provides recommendations for processor layout based on the compset type
    (B=coupled, F=atm-only, I=land-only, etc.) and grid resolution.

    Examples:
        climorc aws cesm suggest-tasks B1850 f19_g17
        climorc aws cesm suggest-tasks FHIST f09_g17 --nodes 4
        climorc aws cesm suggest-tasks I2000Clm50Sp f19_g17
    """
    cfg = _resolve_cluster(cluster)
    resolved_tasks_per_node = tasks_per_node or cfg["tasks_per_node"]

    print_suggest_tasks(
        compset=compset,
        resolution=resolution,
        nodes=nodes,
        tasks_per_node=resolved_tasks_per_node,
        show_xmlchange=show_xmlchange,
        platform_label="AWS ParallelCluster",
    )


@app.command("download")
def aws_cesm_download(
    remote_path: str = typer.Argument(..., help="Path on the head node"),
    local_path: str | None = typer.Argument(None, help="Local destination (defaults to current dir)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile"),
) -> None:
    """Download a file or directory from the cluster head node.

    Uses S3 as a staging area (keyless, works via SSM).
    """
    from climorc.aws.ws import aws_download_from_workstation

    # Delegate to ws download with --headnode
    aws_download_from_workstation(
        remote_path=remote_path,
        local_path=local_path,
        machine_name=None,
        headnode=True,
        key=None,
        cluster=cluster,
        cluster_name=None,
        region=None,
        profile=profile,
    )


@app.command("upload")
def aws_cesm_upload(
    local_path: str = typer.Argument(..., help="Local file or directory to upload"),
    remote_path: str | None = typer.Argument(None, help="Destination path on the head node"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile"),
) -> None:
    """Upload a file or directory to the cluster head node.

    Uses S3 as a staging area (keyless, works via SSM).
    """
    from climorc.aws.ws import aws_upload_to_workstation

    aws_upload_to_workstation(
        local_path=local_path,
        remote_path=remote_path,
        machine_name=None,
        headnode=True,
        key=None,
        cluster=cluster,
        cluster_name=None,
        region=None,
        profile=profile,
    )
