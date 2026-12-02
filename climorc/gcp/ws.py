"""GCP workstation commands: launch, list, ssh, start, stop, destroy, code, download, upload."""

import base64
import contextlib
import os
import tempfile

import typer
from rich.table import Table

from climorc.common.ws_mounts import build_mount_block, build_unmount_block, ws_mount_path
from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.gcp import (
    GCP_DEFAULT_MACHINE_TYPE,
    GCP_DEFAULT_SSH_USER,
    GCP_DEFAULT_ZONE,
    get_cluster_config,
)
from climorc.gcp.auth import check_gcp_authentication, get_gcp_project_id
from climorc.gcp.invoke_gcp_cli import (
    gcp_create_workstation_instance,
    gcp_delete_instance,
    gcp_find_cluster_controller,
    gcp_get_instance_internal_ip,
    gcp_get_instance_status,
    gcp_list_workstation_instances,
    gcp_set_machine_type,
    gcp_start_instance,
    gcp_stop_instance,
)
from climorc.gcp.invoke_ssh import (
    gcp_ensure_iap_ssh_config,
    gcp_iap_scp_download,
    gcp_iap_scp_upload,
    gcp_iap_ssh,
    gcp_iap_ssh_command,
    gcp_open_vscode_remote,
    gcp_refresh_ssh_key,
    gcp_scp_download,
    gcp_scp_upload,
    gcp_ssh_command,
    gcp_ssh_command_result,
    gcp_ssh_to_instance,
    gcp_verify_ssh_connection,
)
from climorc.utils.auth import get_current_user
from climorc.utils.console import console

app = typer.Typer(help="Workstation management commands (GCP)")


def _gcp_mount_block(bucket: str, mount_dir: str, *, required: bool) -> str:
    """Bash block that mounts a GCS bucket via gcsfuse and persists it in fstab."""
    user = settings.gcp.default_ssh_user
    path = ws_mount_path(user, mount_dir)
    mount_cmd = f"gcsfuse --implicit-dirs -o allow_other --uid=$WS_UID --gid=$WS_GID {bucket} {path}"
    return build_mount_block(
        bucket=bucket,
        path=path,
        user=user,
        mount_cmd=mount_cmd,
        fstab_type="gcsfuse",
        fstab_opts="implicit_dirs,allow_other,uid=$WS_UID,gid=$WS_GID,_netdev",
        required=required,
    )


@app.command("launch")
def gcp_create_workstation(
    machine_name: str | None = typer.Argument(
        None, help="Name of the workstation instance to create (defaults to '[username]-ws')"
    ),
    machine_type: str = typer.Option(GCP_DEFAULT_MACHINE_TYPE, "--machine-type", help="Machine type for the instance"),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone for the instance"),
) -> None:
    """Launch a new Ubuntu 22.04 LTS workstation with CESM output bucket mounted."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    machine_name = machine_name or f"{get_current_user()}-ws"

    console.print(f"[blue]Creating workstation instance '{machine_name}'...[/blue]")

    output_dir = settings.paths.ws_output_dir
    default_bucket = settings.gcp.ws_default_bucket

    # Mount only the hardcoded default bucket at launch (best-effort, non-fatal).
    # Additional buckets are mounted on demand with `climorc gcp ws mount`.
    mount_blocks = _gcp_mount_block(default_bucket, output_dir, required=False)

    startup_script = f"""#!/bin/bash
set -e

sudo apt-get update

if ! command -v gcsfuse &> /dev/null; then
    echo "deb https://packages.cloud.google.com/apt gcsfuse-bionic main" | tee /etc/apt/sources.list.d/gcsfuse.list
    curl https://packages.cloud.google.com/apt/doc/apt-key.gpg | apt-key add -
    sudo apt-get update
    sudo apt-get install -y gcsfuse
fi

# Enable allow_other so FUSE mount is visible to all users (e.g. VS Code Remote-SSH)
sed -i 's/#user_allow_other/user_allow_other/' /etc/fuse.conf
{mount_blocks}
echo "Workstation setup complete!" >> /var/log/startup.log
"""

    with tempfile.NamedTemporaryFile(mode="w", suffix=".sh", delete=False) as f:
        f.write(startup_script)
        startup_script_path = f.name

    # Launch as the dedicated least-privilege workstation service account for this
    # zone (created by the GCP iam Terraform module) so climorc can reach the
    # controller over IAP using the instance's own identity — no interactive login
    # or copied creds. Zone-keyed so each region's workstations get their own SA.
    ws_sa_id = settings.gcp.ws_service_account_for_zone(zone)
    ws_service_account = f"{ws_sa_id}@{project_id}.iam.gserviceaccount.com"

    try:
        gcp_create_workstation_instance(
            machine_name, zone, machine_type, ws_service_account, startup_script_path, project_id
        )
        console.print(f"[green]✓ Workstation '{machine_name}' created successfully![/green]")
        console.print(f"[blue]The data bucket will be mounted at ~/{output_dir}[/blue]")
        console.print("[yellow]Note: It may take a few minutes for the startup script to complete.[/yellow]")

    except ClimorcError as e:
        console.print(f"[red]Error creating workstation: {e}[/red]")
        raise typer.Exit(1)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(startup_script_path)


def _run_ws_remote_script(machine_name: str, zone: str, project_id: str, script: str, *, action: str) -> None:
    """Run a privileged bash script on a GCP workstation over IAP SSH and surface output."""
    user = settings.gcp.default_ssh_user
    b64 = base64.b64encode(script.encode()).decode()
    command = f"echo {b64} | base64 -d | sudo bash"
    result = gcp_ssh_command_result(user, machine_name, command, zone, project_id)
    if result.stdout.strip():
        console.print(result.stdout.strip())
    if result.returncode != 0:
        if result.stderr.strip():
            console.print(f"[red]{result.stderr.strip()}[/red]")
        console.print(f"[red]Failed to {action} on '{machine_name}'.[/red]")
        raise typer.Exit(1)


@app.command("mount")
def gcp_mount_bucket(
    bucket: str = typer.Argument(..., help="GCS bucket name to mount"),
    machine_name: str | None = typer.Argument(None, help="Workstation (defaults to '[username]-ws')"),
    mount_dir: str | None = typer.Option(None, "--dir", help="Mount dir under home (defaults to the bucket name)"),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
) -> None:
    """Mount a GCS bucket on a running workstation.

    The mount is persisted in /etc/fstab, so it is remounted automatically every
    time the workstation starts. List mountable buckets with `ws list-buckets`.
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    machine_name = machine_name or f"{get_current_user()}-ws"
    mount_dir = mount_dir or bucket

    console.print(f"[blue]Mounting '{bucket}' at ~/{mount_dir} on '{machine_name}'...[/blue]")
    script = "set -e\n" + _gcp_mount_block(bucket, mount_dir, required=True)
    _run_ws_remote_script(machine_name, zone, project_id, script, action="mount bucket")
    console.print(f"[green]✓ Mounted '{bucket}' at ~/{mount_dir} (persists across restarts)[/green]")


@app.command("unmount")
def gcp_unmount_bucket(
    bucket: str = typer.Argument(..., help="GCS bucket name to unmount"),
    machine_name: str | None = typer.Argument(None, help="Workstation (defaults to '[username]-ws')"),
    mount_dir: str | None = typer.Option(None, "--dir", help="Mount dir under home (defaults to the bucket name)"),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
) -> None:
    """Unmount a GCS bucket from a running workstation and remove its fstab entry."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    machine_name = machine_name or f"{get_current_user()}-ws"
    mount_dir = mount_dir or bucket

    path = ws_mount_path(settings.gcp.default_ssh_user, mount_dir)
    console.print(f"[blue]Unmounting ~/{mount_dir} on '{machine_name}'...[/blue]")
    script = "set -e\n" + build_unmount_block(path=path)
    _run_ws_remote_script(machine_name, zone, project_id, script, action="unmount bucket")
    console.print(f"[green]✓ Unmounted ~/{mount_dir}[/green]")


@app.command("list-buckets")
def gcp_list_buckets() -> None:
    """List known CESM buckets available to mount (the launch default is marked)."""
    default = settings.gcp.ws_default_bucket
    table = Table(title="GCP CESM buckets")
    table.add_column("Bucket", style="cyan")
    table.add_column("Cluster")
    table.add_column("Default", justify="center")
    for alias, cfg in settings.gcp.cluster_configs.items():
        bucket = cfg["gcs_bucket"]
        table.add_row(bucket, alias, "✓" if bucket == default else "")
    console.print(table)
    console.print("[dim]Mount on a running workstation with: climorc gcp ws mount <bucket>[/dim]")


@app.command("list")
def gcp_list_workstations() -> None:
    """List all workstations."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()

    console.print(f"[blue]Listing workstations in project '{project_id}'...[/blue]")

    try:
        output = gcp_list_workstation_instances(project_id)
        if output.strip():
            console.print(output)
        else:
            console.print("[yellow]No workstations found.[/yellow]")

    except ClimorcError as e:
        console.print(f"[red]Error listing instances: {e}[/red]")
        raise typer.Exit(1)


@app.command("ssh")
def gcp_ssh_workstation(
    machine_name: str | None = typer.Argument(
        None, help="Name of the workstation instance to SSH into (defaults to '[username]-ws')"
    ),
    command: list[str] | None = typer.Argument(None, help="Command to run remotely (omit for a shell)"),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
    user: str = typer.Option(GCP_DEFAULT_SSH_USER, help="SSH user (defaults to ubuntu)"),
    controller: bool = typer.Option(False, "--controller", help="Connect to cluster controller instead of workstation"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (only used with --controller)"),
) -> None:
    """SSH into a GCP workstation instance.

    With no COMMAND this opens an interactive shell. With one it runs there and
    exits with the remote status, so it composes in scripts — as `cesm ssh` does.
    Name the workstation explicitly when passing a command, since both are
    positional.

    \b
      climorc gcp ws launch                       # then, on the default box:
      climorc gcp ws ssh my-ws nvidia-smi
      climorc gcp ws ssh my-ws -- df -h /mnt      # -- to pass remote flags
      climorc gcp ws ssh --controller -c euw4     # the cluster controller instead
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    # Space-joined, like ssh itself: the remote shell re-parses the result.
    remote = " ".join(command) if command else None

    if controller:
        cfg = get_cluster_config(cluster)
        controller_info = gcp_find_cluster_controller(cfg["cluster_name"], project_id)
        if not controller_info:
            console.print("[red]Controller not found. Make sure the cluster is deployed.[/red]")
            raise typer.Exit(1)
        controller_node, controller_zone = controller_info
        if remote:
            console.print(f"[blue]Running on controller '{controller_node}' via IAP tunnel: {remote}[/blue]")
        else:
            console.print(f"[blue]Connecting to controller '{controller_node}' via IAP tunnel...[/blue]")
        try:
            rc = gcp_iap_ssh(controller_node, controller_zone, project_id, remote)
            if remote and rc:
                raise typer.Exit(rc)
        except ClimorcError as e:
            console.print(f"[red]Error connecting to controller: {e}[/red]")
            raise typer.Exit(1)
        except KeyboardInterrupt:
            console.print("\n[yellow]SSH connection interrupted by user.[/yellow]")
    else:
        machine_name = machine_name or f"{get_current_user()}-ws"
        try:
            if remote:
                console.print(f"[blue]Running on '{machine_name}' as '{user}': {remote}[/blue]")
                # user@name, since a workstation has real user accounts unlike the
                # controller. Streams, and returns the remote status to propagate.
                rc = gcp_iap_ssh(f"{user}@{machine_name}", zone, project_id, remote)
                if rc:
                    raise typer.Exit(rc)
            else:
                console.print(f"[blue]Connecting to workstation '{machine_name}' as user '{user}'...[/blue]")
                gcp_ssh_to_instance(user, machine_name, zone, project_id)
        except ClimorcError as e:
            console.print(f"[red]Error connecting to workstation: {e}[/red]")
            console.print(
                "[yellow]The workstation may not be ready yet."
                " If you just created it, consider waiting a moment before retrying.[/yellow]"
            )
            raise typer.Exit(1)
        except KeyboardInterrupt:
            console.print("\n[yellow]SSH connection interrupted by user.[/yellow]")


@app.command("start")
def gcp_start_workstation(
    machine_name: str | None = typer.Argument(
        None, help="Name of the workstation instance to start (defaults to '[username]-ws')"
    ),
    instance_type: str | None = typer.Option(
        None, "--instance-type", "-t", help="Change machine type before starting (e.g., n2-standard-8, e2-standard-4)"
    ),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
) -> None:
    """Start a workstation instance.

    Optionally change the machine type before starting with --instance-type.
    The instance must be stopped to change its type.
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    machine_name = machine_name or f"{get_current_user()}-ws"

    console.print(f"[blue]Starting workstation instance '{machine_name}'...[/blue]")

    try:
        if instance_type:
            status = gcp_get_instance_status(machine_name, zone, project_id)
            if status != "TERMINATED":
                console.print(
                    f"[red]Error: Instance must be stopped to change machine type (current status: {status})[/red]"
                )
                console.print("[yellow]Run 'climorc gcp ws stop' first[/yellow]")
                raise typer.Exit(1)

            console.print(f"[blue]Changing machine type to {instance_type}...[/blue]")
            gcp_set_machine_type(machine_name, zone, instance_type, project_id)
            console.print(f"[green]✓ Machine type changed to {instance_type}[/green]")

        gcp_start_instance(machine_name, zone, project_id)
        console.print(f"[green]✓ Workstation '{machine_name}' started successfully![/green]")

    except ClimorcError as e:
        console.print(f"[red]Error starting workstation: {e}[/red]")
        raise typer.Exit(1)


@app.command("stop")
def gcp_stop_workstation(
    machine_name: str | None = typer.Argument(
        None, help="Name of the workstation instance to stop (defaults to '[username]-ws')"
    ),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
) -> None:
    """Stop a workstation instance."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    machine_name = machine_name or f"{get_current_user()}-ws"

    console.print(f"[blue]Stopping workstation instance '{machine_name}'...[/blue]")

    try:
        gcp_stop_instance(machine_name, zone, project_id)
        console.print(f"[green]✓ Workstation '{machine_name}' stopped successfully![/green]")

    except ClimorcError as e:
        console.print(f"[red]Error stopping workstation: {e}[/red]")
        raise typer.Exit(1)


@app.command("destroy")
def gcp_destroy_workstation(
    machine_name: str | None = typer.Argument(
        None, help="Name of the workstation instance to destroy (defaults to '[username]-ws')"
    ),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt"),
) -> None:
    """Destroy a workstation instance."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    machine_name = machine_name or f"{get_current_user()}-ws"

    console.print(f"[red]WARNING: You are about to destroy workstation '{machine_name}'[/red]")
    console.print("[yellow]This action cannot be undone.[/yellow]")

    # The typed-name prompt is the guard for an interactive destroy; --yes is the
    # escape hatch for scripted teardown, matching `cluster destroy`. Without it a
    # workstation could only ever be destroyed by hand.
    if not yes:
        confirmation = typer.prompt(f"Please type the machine name '{machine_name}' to confirm")
        if confirmation != machine_name:
            console.print("[red]Machine name does not match. Destroy operation cancelled.[/red]")
            raise typer.Exit(1)

    console.print(f"[yellow]Destroying workstation instance '{machine_name}'...[/yellow]")

    try:
        gcp_delete_instance(machine_name, zone, project_id)
        console.print(f"[green]✓ Workstation '{machine_name}' destroyed successfully![/green]")

    except ClimorcError as e:
        console.print(f"[red]Error destroying workstation: {e}[/red]")
        raise typer.Exit(1)


@app.command("code")
def gcp_vscode_workstation(
    machine_name: str | None = typer.Argument(
        None, help="Name of the workstation instance to connect to (defaults to '[username]-ws')"
    ),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
    user: str = typer.Option(GCP_DEFAULT_SSH_USER, help="SSH user (defaults to ubuntu)"),
    controller: bool = typer.Option(False, "--controller", help="Connect to cluster controller instead of workstation"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (only used with --controller)"),
) -> None:
    """Open VS Code connected to a workstation instance.

    Use --controller to connect to the cluster controller via IAP tunnel instead.
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()

    if controller:
        cfg = get_cluster_config(cluster)
        controller_info = gcp_find_cluster_controller(cfg["cluster_name"], project_id)
        if not controller_info:
            console.print("[red]Controller not found. Make sure the cluster is deployed.[/red]")
            raise typer.Exit(1)
        controller_node, controller_zone = controller_info
        host_alias = "gcp-cesm-controller"
        console.print("[blue]Refreshing SSH key on controller...[/blue]")
        gcp_refresh_ssh_key(controller_node, controller_zone, project_id)
        internal_ip = gcp_get_instance_internal_ip(controller_node, controller_zone, project_id)
        gcp_ensure_iap_ssh_config(host_alias, controller_node, project_id, controller_zone, internal_ip=internal_ip)
        console.print("[blue]Verifying SSH connection...[/blue]")
        gcp_verify_ssh_connection(controller_node, controller_zone, project_id)
        remote_host = f"ssh-remote+{host_alias}"
        remote_path = "/shared/cesm"
        console.print(f"[blue]Launching VS Code with remote: {remote_path} (via IAP tunnel)[/blue]")
        try:
            gcp_open_vscode_remote(remote_host, remote_path)
        except ClimorcError as e:
            console.print(f"[red]Error opening VS Code: {e}[/red]")
            raise typer.Exit(1)
    else:
        machine_name = machine_name or f"{get_current_user()}-ws"
        console.print(f"[blue]Opening VS Code for workstation '{machine_name}'...[/blue]")
        try:
            host_alias = f"gcp-ws-{machine_name}"
            console.print("[blue]Refreshing SSH key on workstation...[/blue]")
            gcp_refresh_ssh_key(machine_name, zone, project_id, user=user)
            internal_ip = gcp_get_instance_internal_ip(machine_name, zone, project_id)
            gcp_ensure_iap_ssh_config(host_alias, machine_name, project_id, zone, user=user, internal_ip=internal_ip)
            console.print("[blue]Verifying SSH connection...[/blue]")
            gcp_verify_ssh_connection(machine_name, zone, project_id, user=user)
            remote_host = f"ssh-remote+{host_alias}"
            remote_path = f"/home/{user}/{settings.paths.ws_output_dir}"
            console.print(f"[blue]Launching VS Code with remote: {remote_path} (via IAP tunnel)[/blue]")
            gcp_open_vscode_remote(remote_host, remote_path)
        except ClimorcError as e:
            console.print(f"[red]Error opening VS Code: {e}[/red]")
            console.print("[yellow]Make sure VS Code is installed and the 'code' command is in your PATH.[/yellow]")
            raise typer.Exit(1)


@app.command("download")
def gcp_download_from_workstation(
    remote_path: str = typer.Argument(..., help="Path to the file or directory on the remote workstation"),
    local_path: str | None = typer.Argument(
        None, help="Local destination path (defaults to current directory with remote filename)"
    ),
    machine_name: str | None = typer.Option(
        None, help="Name of the workstation instance (defaults to '[username]-ws')"
    ),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
    user: str = typer.Option(GCP_DEFAULT_SSH_USER, help="SSH user (defaults to ubuntu)"),
    controller: bool = typer.Option(
        False, "--controller", help="Download from cluster controller instead of workstation"
    ),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (only used with --controller)"),
) -> None:
    """Download a file or directory from a workstation instance.

    Use --controller to download from the cluster controller via IAP tunnel instead.
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()

    if not local_path:
        local_path = os.path.basename(remote_path)

    if controller:
        cfg = get_cluster_config(cluster)
        controller_info = gcp_find_cluster_controller(cfg["cluster_name"], project_id)
        if not controller_info:
            console.print("[red]Controller not found. Make sure the cluster is deployed.[/red]")
            raise typer.Exit(1)
        controller_node, controller_zone = controller_info
        console.print(f"[blue]Downloading from controller '{controller_node}': {remote_path} -> {local_path}[/blue]")
        try:
            gcp_iap_scp_download(controller_node, remote_path, local_path, controller_zone, project_id)
            console.print(f"[green]✓ Downloaded successfully to '{local_path}'[/green]")
        except ClimorcError as e:
            console.print(f"[red]Error downloading: {e}[/red]")
            raise typer.Exit(1)
    else:
        machine_name = machine_name or f"{get_current_user()}-ws"
        console.print(f"[blue]Downloading from workstation '{machine_name}': {remote_path} -> {local_path}[/blue]")
        try:
            gcp_scp_download(user, machine_name, remote_path, local_path, zone, project_id)
            console.print(f"[green]✓ Downloaded successfully to '{local_path}'[/green]")
        except ClimorcError as e:
            console.print(f"[red]Error downloading: {e}[/red]")
            raise typer.Exit(1)


@app.command("upload")
def gcp_upload_to_workstation(
    local_path: str = typer.Argument(..., help="Path to the local file or directory to upload"),
    remote_path: str | None = typer.Argument(
        None, help="Destination path on remote workstation (defaults to /home/ubuntu/ws-uploads/)"
    ),
    machine_name: str | None = typer.Option(
        None, help="Name of the workstation instance (defaults to '[username]-ws')"
    ),
    zone: str = typer.Option(GCP_DEFAULT_ZONE, help="Zone of the instance"),
    user: str = typer.Option(GCP_DEFAULT_SSH_USER, help="SSH user (defaults to ubuntu)"),
    controller: bool = typer.Option(False, "--controller", help="Upload to cluster controller instead of workstation"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (only used with --controller)"),
) -> None:
    """Upload a file or directory to a workstation instance.

    Use --controller to upload to the cluster controller via IAP tunnel instead.
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()

    if not os.path.exists(local_path):
        console.print(f"[red]Error: Local path '{local_path}' does not exist[/red]")
        raise typer.Exit(1)

    # Strip trailing slash so scp copies the directory itself, not its contents
    local_path = local_path.rstrip("/")

    if controller:
        cfg = get_cluster_config(cluster)
        controller_info = gcp_find_cluster_controller(cfg["cluster_name"], project_id)
        if not controller_info:
            console.print("[red]Controller not found. Make sure the cluster is deployed.[/red]")
            raise typer.Exit(1)
        controller_node, controller_zone = controller_info
        default_upload_path = f"~/{settings.paths.ws_upload_dir}/"
        dest_path = remote_path or default_upload_path
        console.print(f"[blue]Uploading to controller '{controller_node}': {local_path} -> {dest_path}[/blue]")
        try:
            if dest_path == default_upload_path or dest_path.startswith(default_upload_path):
                gcp_iap_ssh_command(controller_node, controller_zone, project_id, f"mkdir -p {default_upload_path}")
            gcp_iap_scp_upload(local_path, controller_node, dest_path, controller_zone, project_id)
            console.print(f"[green]✓ Uploaded successfully to '{dest_path}'[/green]")
        except ClimorcError as e:
            console.print(f"[red]Error uploading: {e}[/red]")
            raise typer.Exit(1)
    else:
        machine_name = machine_name or f"{get_current_user()}-ws"
        default_upload_path = f"/home/{user}/{settings.paths.ws_upload_dir}/"
        if not remote_path:
            remote_path = default_upload_path

        console.print(f"[blue]Uploading to workstation '{machine_name}': {local_path} -> {remote_path}[/blue]")

        try:
            if remote_path == default_upload_path or remote_path.startswith(default_upload_path):
                gcp_ssh_command(user, machine_name, f"mkdir -p {default_upload_path}", zone, project_id)

            gcp_scp_upload(local_path, user, machine_name, remote_path, zone, project_id)
            console.print(f"[green]✓ Uploaded successfully to '{remote_path}'[/green]")

        except ClimorcError as e:
            console.print(f"[red]Error uploading: {e}[/red]")
            raise typer.Exit(1)
