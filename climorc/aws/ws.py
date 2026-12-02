"""AWS workstation commands: launch, list, ssh, start, stop, destroy, code, download, upload, setup-claude."""

import base64
import contextlib
import os
import time
import uuid
from pathlib import Path
from typing import NamedTuple

import typer
from rich.table import Table

from climorc.aws import (
    AWS_DEFAULT_PROFILE,
    AWS_DEFAULT_SSH_USER,
    AWS_WS_INSTANCE_TYPE,
    get_cluster_config,
)
from climorc.aws.auth import check_aws_authentication
from climorc.aws.invoke_aws_cli import (
    create_workstation_ec2_instance,
    find_latest_ubuntu_ami,
    list_workstation_instances,
    modify_ec2_instance_type,
    s3_cp,
    s3_rm,
    ssm_get_command_status,
    ssm_send_shell_command,
    ssm_wait_for_command,
    start_ec2_instance,
    stop_ec2_instance,
    terminate_ec2_instance,
    wait_for_ec2_instance_running,
)
from climorc.aws.invoke_ssh import (
    open_vscode_remote,
    ssm_scp_download,
    ssm_scp_upload,
    ssm_ssh_mkdir,
    ssm_ssh_remote_command,
    ssm_start_session,
)
from climorc.aws.query import (
    get_aws_private_subnet_with_nat,
    get_aws_s3_bucket_from_cluster,
    get_aws_vpc_and_subnet_from_cluster,
    get_aws_workstation_instance_id,
    get_aws_workstation_state,
    get_parallelcluster_head_node_instance_id,
    make_aws_env,
)
from climorc.aws.ssh import (
    check_ssm_plugin_installed,
    ensure_ssm_ssh_config,
)
from climorc.common.ws_mounts import build_mount_block, build_unmount_block, ws_mount_path
from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.utils.auth import get_current_user
from climorc.utils.console import console


def _resolve_machine_name(machine_name: str | None) -> str:
    """Resolve machine name, defaulting to USERNAME-ws."""
    return machine_name or f"{get_current_user()}-ws"


class _TargetInfo(NamedTuple):
    target_type: str  # "headnode" or "machine"
    target_name: str  # machine name or cluster name
    instance_id: str | None  # for SSM
    user: str  # SSH user
    remote_path: str  # default remote dir


def _resolve_target(
    headnode: bool,
    machine_name: str | None,
    cluster_name: str,
    region: str,
    profile: str,
) -> _TargetInfo:
    """Resolve headnode-vs-workstation target, looking up instance ID."""
    if headnode and machine_name:
        console.print("[red]Error: Cannot specify both MACHINE_NAME and --headnode[/red]")
        raise typer.Exit(1)

    if headnode:
        instance_id = get_parallelcluster_head_node_instance_id(cluster_name, region, profile)
        return _TargetInfo(
            target_type="headnode",
            target_name=cluster_name,
            instance_id=instance_id,
            user=AWS_DEFAULT_SSH_USER,
            remote_path=settings.paths.shared_cesm_dir,
        )

    name = _resolve_machine_name(machine_name)
    instance_id = get_aws_workstation_instance_id(name, region, profile)
    return _TargetInfo(
        target_type="machine",
        target_name=name,
        instance_id=instance_id,
        user=AWS_DEFAULT_SSH_USER,
        remote_path=f"/home/{AWS_DEFAULT_SSH_USER}/{settings.paths.ws_output_dir}",
    )


def _aws_mount_block(bucket: str, mount_dir: str, *, required: bool) -> str:
    """Bash block that mounts an S3 bucket via s3fs and persists it in fstab."""
    user = settings.aws.default_ssh_user
    path = ws_mount_path(user, mount_dir)
    mount_cmd = f"s3fs {bucket} {path} -o iam_role=auto -o allow_other -o uid=$WS_UID -o gid=$WS_GID -o umask=0022"
    return build_mount_block(
        bucket=bucket,
        path=path,
        user=user,
        mount_cmd=mount_cmd,
        fstab_type="fuse.s3fs",
        fstab_opts="_netdev,iam_role=auto,allow_other,uid=$WS_UID,gid=$WS_GID,umask=0022",
        required=required,
    )


def _build_ws_user_data(s3_bucket: str) -> str:
    """Build base64-encoded EC2 user data for workstation startup."""
    user = settings.aws.default_ssh_user
    output_dir = settings.paths.ws_output_dir
    upload_dir = settings.paths.ws_upload_dir
    mount_block = _aws_mount_block(s3_bucket, output_dir, required=False)
    script = f"""#!/bin/bash
set -e

exec > >(tee /var/log/user-data.log|logger -t user-data -s 2>/dev/console) 2>&1
echo "Starting workstation setup..."

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get upgrade -y

DEBIAN_FRONTEND=noninteractive apt-get install -y s3fs unzip

curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o /tmp/awscliv2.zip
unzip -q /tmp/awscliv2.zip -d /tmp
/tmp/aws/install
rm -rf /tmp/awscliv2.zip /tmp/aws

# SSM Session Manager plugin: required for the `aws ssm start-session` ProxyCommand
# that climorc uses to SSH to the cluster head node over SSM (see climorc/aws/ssh.py).
SMP_URL=https://s3.amazonaws.com/session-manager-downloads/plugin/latest/ubuntu_64bit/session-manager-plugin.deb
curl -fsSL "$SMP_URL" -o /tmp/session-manager-plugin.deb
DEBIAN_FRONTEND=noninteractive dpkg -i /tmp/session-manager-plugin.deb
rm -f /tmp/session-manager-plugin.deb

echo "user_allow_other" >> /etc/fuse.conf

# climorc on the workstation authenticates via the attached IAM instance role,
# not a named profile. An empty CLIMORC_AWS_DEFAULT_PROFILE selects the default
# credential chain (see make_aws_env), so no AWS credentials are ever copied here.
echo 'export CLIMORC_AWS_DEFAULT_PROFILE=' > /etc/profile.d/climorc.sh
chmod 644 /etc/profile.d/climorc.sh

echo "Installing Node.js and Claude Code..."
curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
apt-get install -y nodejs
npm install -g @anthropic-ai/claude-code
echo "Claude Code $(claude --version) installed"

mkdir -p /home/{user}/.claude
chown {user}:{user} /home/{user}/.claude

mkdir -p /home/{user}/{upload_dir}
chown {user}:{user} /home/{user}/{upload_dir}

echo "Mounting S3 bucket {s3_bucket}..."
{mount_block}

echo "Workstation machine setup complete!"
"""
    return base64.b64encode(script.encode()).decode()


app = typer.Typer(help="Workstation management commands (AWS)")


@app.command("launch")
def aws_launch_workstation(
    machine_name: str | None = typer.Argument(
        None, help="Name of the workstation to create (defaults to 'USERNAME-ws')"
    ),
    instance_type: str = typer.Option(AWS_WS_INSTANCE_TYPE, "--instance-type", "-t", help="EC2 instance type"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    cluster_name: str | None = typer.Option(
        None, help="ParallelCluster to derive network config from (overrides --cluster)"
    ),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Launch a workstation with S3 bucket mounted.

    If the machine already exists and is running, shows its info.
    If the machine exists but is stopped, starts it.
    Otherwise, creates a new machine.
    """
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    cluster_name = cluster_name or cfg["cluster_name"]
    machine_name = _resolve_machine_name(machine_name)
    env = make_aws_env(profile, region)

    console.print(f"[blue]Checking for existing machine '{machine_name}'...[/blue]")
    state, instance_id = get_aws_workstation_state(machine_name, region, profile)

    if state == "running":
        console.print(f"[green]✓ Machine '{machine_name}' is already running[/green]")
        console.print(f"[blue]Instance ID: {instance_id}[/blue]")
        console.print("[blue]SSH: climorc aws ws ssh[/blue]")
        return

    if state == "stopped":
        console.print(f"[blue]Machine '{machine_name}' is stopped. Starting it...[/blue]")
        start_ec2_instance(instance_id, region, env)

        console.print("[blue]Waiting for instance to be running...[/blue]")
        wait_for_ec2_instance_running(instance_id, region, env)

        console.print(f"[green]✓ Machine '{machine_name}' is now running[/green]")
        console.print(f"[blue]Instance ID: {instance_id}[/blue]")
        console.print("[blue]SSH: climorc aws ws ssh[/blue]")
        return

    if state in ("pending", "stopping", "shutting-down"):
        console.print(f"[yellow]Machine '{machine_name}' is in '{state}' state. Please wait and try again.[/yellow]")
        raise typer.Exit(1)

    console.print(f"[blue]Creating workstation '{machine_name}'...[/blue]")

    vpc_id, _head_subnet, security_group_id = get_aws_vpc_and_subnet_from_cluster(cluster_name, region, profile)

    if not vpc_id or not security_group_id:
        console.print(f"[red]Error: Could not get network config from cluster '{cluster_name}'[/red]")
        console.print("[yellow]Make sure the ParallelCluster exists and is running.[/yellow]")
        raise typer.Exit(1)

    # Workstations launch with no public IP (--no-associate-public-ip-address), so
    # they must sit in a private subnet that has NAT egress — otherwise the SSM
    # agent can't register (no `ws ssh`/`code`/`mount`) and user-data's apt/Node
    # installs fail. The head node lives in a public subnet, so don't reuse it.
    subnet_id = get_aws_private_subnet_with_nat(vpc_id, region, profile)
    if not subnet_id:
        console.print(f"[red]Error: No private NAT-routed subnet found in VPC '{vpc_id}'.[/red]")
        console.print(
            "[yellow]Workstations need a private subnet with a NAT default route for SSM + internet egress.[/yellow]"
        )
        raise typer.Exit(1)

    # Mount the configured default bucket. The workstation is an
    # analysis box, not tied to this cluster; mount others on demand with
    # `climorc aws ws mount`. --cluster still determines network placement above.
    s3_bucket = settings.aws.ws_default_bucket

    console.print("[blue]Finding latest Ubuntu 24.04 LTS AMI...[/blue]")
    ami_id = find_latest_ubuntu_ami(region, env)
    if not ami_id:
        console.print("[red]Error: Could not find Ubuntu 24.04 LTS AMI[/red]")
        raise typer.Exit(1)
    console.print(f"[green]✓ Found AMI: {ami_id}[/green]")

    user_data = _build_ws_user_data(s3_bucket)

    try:
        instance_id = create_workstation_ec2_instance(
            machine_name, ami_id, instance_type, subnet_id, security_group_id, user_data, region, env
        )
    except ClimorcError as e:
        console.print(f"[red]Error creating instance: {e}[/red]")
        raise typer.Exit(1)

    console.print(f"[green]✓ Workstation machine '{machine_name}' created (Instance ID: {instance_id})[/green]")

    console.print("[blue]Waiting for instance to be running...[/blue]")
    wait_for_ec2_instance_running(instance_id, region, env)

    console.print("[green]✓ Instance is running![/green]")
    console.print(f"[blue]S3 bucket will be mounted at ~/{settings.paths.ws_output_dir}[/blue]")
    console.print("[blue]Claude Code will be installed automatically[/blue]")
    console.print("[yellow]Note: It may take a few minutes for the startup script to complete.[/yellow]")
    console.print(f"[blue]SSH: climorc aws ws ssh {machine_name}[/blue]")
    console.print(f"[blue]Setup Claude credentials: climorc aws ws setup-claude {machine_name}[/blue]")


@app.command("list")
def aws_list_workstations(
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """List all workstations."""
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]

    console.print(f"[blue]Listing workstations in region '{region}'...[/blue]")

    env = make_aws_env(profile, region)

    try:
        output = list_workstation_instances(region, env)
        if output.strip():
            console.print(output)
        else:
            console.print("[yellow]No workstations found.[/yellow]")

    except ClimorcError as e:
        console.print(f"[red]Error listing instances: {e}[/red]")
        raise typer.Exit(1)


@app.command("start")
def aws_start_workstation(
    machine_name: str | None = typer.Argument(None, help="Name of the machine to start (defaults to USERNAME-ws)"),
    instance_type: str | None = typer.Option(
        None, "--instance-type", "-t", help="Change instance type before starting (e.g., t3.xlarge, r5.2xlarge)"
    ),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Start a stopped workstation.

    Optionally change the instance type before starting with --instance-type.
    The instance must be stopped to change its type.
    """
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    machine_name = _resolve_machine_name(machine_name)

    console.print(f"[blue]Starting workstation '{machine_name}'...[/blue]")

    ws_instance_id = get_aws_workstation_instance_id(machine_name, region, profile)
    if not ws_instance_id:
        console.print(f"[red]Error: Workstation machine '{machine_name}' not found[/red]")
        raise typer.Exit(1)

    env = make_aws_env(profile, region)

    try:
        if instance_type:
            state, _ = get_aws_workstation_state(machine_name, region, profile)
            if state != "stopped":
                console.print(
                    f"[red]Error: Instance must be stopped to change instance type (current state: {state})[/red]"
                )
                console.print("[yellow]Run 'climorc aws ws stop' first[/yellow]")
                raise typer.Exit(1)

            console.print(f"[blue]Changing instance type to {instance_type}...[/blue]")
            modify_ec2_instance_type(ws_instance_id, instance_type, region, env)
            console.print(f"[green]✓ Instance type changed to {instance_type}[/green]")

        start_ec2_instance(ws_instance_id, region, env)

        console.print("[blue]Waiting for instance to be running...[/blue]")
        wait_for_ec2_instance_running(ws_instance_id, region, env)
        console.print(f"[green]✓ Workstation machine '{machine_name}' started![/green]")

    except ClimorcError as e:
        console.print(f"[red]Error starting instance: {e}[/red]")
        raise typer.Exit(1)


@app.command("stop")
def aws_stop_workstation(
    machine_name: str | None = typer.Argument(None, help="Name of the machine to stop (defaults to USERNAME-ws)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Stop a workstation."""
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    machine_name = _resolve_machine_name(machine_name)

    console.print(f"[blue]Stopping workstation '{machine_name}'...[/blue]")

    ws_instance_id = get_aws_workstation_instance_id(machine_name, region, profile)
    if not ws_instance_id:
        console.print(f"[red]Error: Workstation machine '{machine_name}' not found[/red]")
        raise typer.Exit(1)

    env = make_aws_env(profile, region)

    try:
        stop_ec2_instance(ws_instance_id, region, env)
        console.print(f"[green]✓ Workstation machine '{machine_name}' is stopping...[/green]")

    except ClimorcError as e:
        console.print(f"[red]Error stopping instance: {e}[/red]")
        raise typer.Exit(1)


@app.command("destroy")
def aws_destroy_workstation(
    machine_name: str | None = typer.Argument(None, help="Name of the machine to destroy (defaults to USERNAME-ws)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt"),
) -> None:
    """Destroy a workstation."""
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    machine_name = _resolve_machine_name(machine_name)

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

    ws_instance_id = get_aws_workstation_instance_id(machine_name, region, profile)
    if not ws_instance_id:
        console.print(f"[red]Error: Workstation machine '{machine_name}' not found[/red]")
        raise typer.Exit(1)

    env = make_aws_env(profile, region)

    try:
        terminate_ec2_instance(ws_instance_id, region, env)
        console.print(f"[green]✓ Workstation machine '{machine_name}' is being terminated...[/green]")

    except ClimorcError as e:
        console.print(f"[red]Error terminating instance: {e}[/red]")
        raise typer.Exit(1)


@app.command("ssh")
def aws_ssh_workstation(
    machine_name: str | None = typer.Argument(None, help="Name of workstation (defaults to USERNAME-ws)"),
    command: list[str] | None = typer.Argument(None, help="Command to run remotely (omit for a shell)"),
    headnode: bool = typer.Option(False, "--headnode", help="Connect to the cluster head node instead"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    cluster_name: str | None = typer.Option(None, help="ParallelCluster name (overrides --cluster)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """SSH into a workstation or the cluster head node via SSM.

    By default connects to USERNAME-ws. Use --headnode for head node access.

    With no COMMAND this opens an interactive session. With one it runs there and
    exits with the remote status, so it composes in scripts — as `cesm ssh` does.
    Name the workstation explicitly when passing a command, since both are
    positional.

    \b
      climorc aws ws ssh my-ws df -h
      climorc aws ws ssh my-ws -- ls -la /shared    # -- to pass remote flags
    """
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    cluster_name = cluster_name or cfg["cluster_name"]
    target = _resolve_target(headnode, machine_name, cluster_name, region, profile)

    if not check_ssm_plugin_installed():
        console.print("[red]Error: AWS SSM Session Manager plugin is not installed.[/red]")
        console.print(
            "[yellow]Install it from: https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html[/yellow]"
        )
        raise typer.Exit(1)

    if not target.instance_id:
        if target.target_type == "headnode":
            console.print(f"[red]Error: Could not get head node instance ID for cluster '{cluster_name}'[/red]")
        else:
            console.print(f"[red]Error: Workstation machine '{target.target_name}' not found or not running[/red]")
        raise typer.Exit(1)

    # Space-joined, like ssh itself: the remote shell re-parses the result.
    remote = " ".join(command) if command else None

    if remote:
        console.print(f"[blue]Running on '{target.target_name}' via SSM: {remote}[/blue]")
    elif target.target_type == "headnode":
        console.print(f"[blue]Connecting to head node of cluster '{cluster_name}' via SSM...[/blue]")
        console.print(f"[dim]Tip: Run 'sudo su - {target.user}' then 'cd {settings.paths.cesm_install_path}'[/dim]")
    else:
        console.print(f"[blue]Connecting to workstation '{target.target_name}' via SSM...[/blue]")
        console.print(f"[dim]Tip: Run 'sudo su - {target.user}' to switch to ubuntu user[/dim]")

    try:
        if remote:
            # Over the SSM ssh proxy rather than an SSM session: that needs a TTY.
            # This also lands as the real user, so the command sees a normal env.
            result = ssm_ssh_remote_command(target.instance_id, target.user, remote, region, profile, capture=False)
            if result.returncode:
                raise typer.Exit(result.returncode)
        else:
            ssm_start_session(target.instance_id, region, profile)
    except ClimorcError as e:
        console.print(f"[red]Error connecting: {e}[/red]")
        raise typer.Exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]SSM session interrupted by user.[/yellow]")


@app.command("code")
def aws_vscode_workstation(
    machine_name: str | None = typer.Argument(None, help="Name of workstation (defaults to USERNAME-ws)"),
    command: list[str] | None = typer.Argument(None, help="Command to run remotely (omit for a shell)"),
    headnode: bool = typer.Option(False, "--headnode", help="Connect to the cluster head node instead"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    cluster_name: str | None = typer.Option(None, help="ParallelCluster name (overrides --cluster)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Open VS Code connected to a workstation or the cluster head node.

    By default connects to USERNAME-ws. Use --headnode for head node access.
    Uses SSM SSH proxy for the connection.
    """
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    cluster_name = cluster_name or cfg["cluster_name"]
    target = _resolve_target(headnode, machine_name, cluster_name, region, profile)

    if not check_ssm_plugin_installed():
        console.print("[red]Error: AWS SSM Session Manager plugin is not installed.[/red]")
        console.print(
            "[yellow]Install it from: https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html[/yellow]"
        )
        raise typer.Exit(1)

    if not target.instance_id:
        if target.target_type == "headnode":
            console.print(f"[red]Error: Could not get head node instance ID for cluster '{cluster_name}'[/red]")
        else:
            console.print(f"[red]Error: Workstation machine '{target.target_name}' not found or not running[/red]")
        raise typer.Exit(1)

    if target.target_type == "headnode":
        console.print(f"[blue]Opening VS Code for head node of cluster '{cluster_name}' via SSM...[/blue]")
        host_alias = f"cesm-head-{cluster_name}"
    else:
        console.print(f"[blue]Opening VS Code for workstation '{target.target_name}' via SSM...[/blue]")
        host_alias = f"cesm-ws-{target.target_name}"

    ensure_ssm_ssh_config(host_alias, target.instance_id, target.user, region, profile)
    console.print(f"[blue]SSH config updated for host alias '{host_alias}'[/blue]")

    remote_host = f"ssh-remote+{host_alias}"

    try:
        console.print(f"[blue]Launching VS Code with remote: {target.remote_path}[/blue]")
        open_vscode_remote(remote_host, target.remote_path)

    except ClimorcError as e:
        console.print(f"[red]Error opening VS Code: {e}[/red]")
        console.print("[yellow]Make sure VS Code is installed and the 'code' command is in your PATH.[/yellow]")
        raise typer.Exit(1)


@app.command("download")
def aws_download_from_workstation(
    remote_path: str = typer.Argument(..., help="Path to the file or directory on the remote machine"),
    local_path: str | None = typer.Argument(
        None, help="Local destination path (defaults to current directory with remote filename)"
    ),
    machine_name: str | None = typer.Option(
        None, "--machine", "-m", help="Name of workstation (defaults to USERNAME-ws)"
    ),
    headnode: bool = typer.Option(False, "--headnode", help="Download from the cluster head node instead"),
    key: str | None = typer.Option(None, "--key", "-k", help="Path to SSH private key for SCP transfer (bypasses S3)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    cluster_name: str | None = typer.Option(None, help="ParallelCluster name (overrides --cluster)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Download a file or directory from a workstation (default: USERNAME-ws) or the head node.

    By default uses S3 as a staging area (keyless, works via SSM).
    Use --key to fall back to direct SCP over SSM proxy.
    """
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    cluster_name = cluster_name or cfg["cluster_name"]
    target = _resolve_target(headnode, machine_name, cluster_name, region, profile)

    source_desc = (
        f"head node of cluster '{cluster_name}'"
        if target.target_type == "headnode"
        else f"workstation '{target.target_name}'"
    )

    if not local_path:
        local_path = os.path.basename(remote_path)

    console.print(f"[blue]Downloading from {source_desc}: {remote_path} -> {local_path}[/blue]")

    if not target.instance_id:
        if target.target_type == "headnode":
            console.print(f"[red]Error: Could not get head node instance ID for cluster '{cluster_name}'[/red]")
        else:
            console.print(f"[red]Error: Workstation '{target.target_name}' not found or not running[/red]")
        raise typer.Exit(1)

    if key:
        try:
            ssm_scp_download(target.user, target.instance_id, remote_path, local_path, region, profile, key_path=key)
            console.print(f"[green]✓ Downloaded successfully to '{local_path}'[/green]")
        except ClimorcError as e:
            console.print(f"[red]Error downloading: {e}[/red]")
            raise typer.Exit(1)
        return

    env = make_aws_env(profile, region)
    s3_bucket = get_aws_s3_bucket_from_cluster(cluster_name, region, profile)
    transfer_id = uuid.uuid4().hex[:12]
    s3_staging_prefix = f"s3://{s3_bucket}/_climorc_transfers/{transfer_id}"
    basename = os.path.basename(remote_path.rstrip("/"))
    s3_staging_path = f"{s3_staging_prefix}/{basename}"

    try:
        console.print("[blue]Copying from instance to S3 staging...[/blue]")
        # Shell script that detects file vs dir and uses --recursive if needed
        copy_script = (
            f'if [ -d "{remote_path}" ]; then '
            f'  aws s3 cp "{remote_path}" "{s3_staging_path}" --recursive --region {region}; '
            f"else "
            f'  aws s3 cp "{remote_path}" "{s3_staging_path}" --region {region}; '
            f"fi"
        )
        command_id = ssm_send_shell_command(target.instance_id, [copy_script], region, env)
        ssm_wait_for_command(command_id, target.instance_id, region, env)

        console.print("[blue]Downloading from S3 staging to local...[/blue]")
        # Check if the S3 path is a "directory" (has children) by trying non-recursive first;
        # if the remote was a dir, the S3 staging path will contain multiple objects
        try:
            s3_cp(s3_staging_path, local_path, region, env)
        except ClimorcError:
            # Remote was a directory — download recursively
            s3_cp(s3_staging_path, local_path, region, env, recursive=True)

        console.print(f"[green]✓ Downloaded successfully to '{local_path}'[/green]")
    except ClimorcError as e:
        console.print(f"[red]Error downloading: {e}[/red]")
        raise typer.Exit(1)
    finally:
        with contextlib.suppress(ClimorcError):
            s3_rm(f"{s3_staging_prefix}/", region, env, recursive=True)


@app.command("upload")
def aws_upload_to_workstation(
    local_path: str = typer.Argument(..., help="Path to the local file or directory to upload"),
    remote_path: str | None = typer.Argument(
        None, help="Destination path on remote machine (defaults to ~/ws-uploads/)"
    ),
    machine_name: str | None = typer.Option(
        None, "--machine", "-m", help="Name of workstation (defaults to USERNAME-ws)"
    ),
    headnode: bool = typer.Option(False, "--headnode", help="Upload to the cluster head node instead"),
    key: str | None = typer.Option(None, "--key", "-k", help="Path to SSH private key for SCP transfer (bypasses S3)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    cluster_name: str | None = typer.Option(None, help="ParallelCluster name (overrides --cluster)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Upload a file or directory to a workstation (default: USERNAME-ws) or the head node.

    By default uses S3 as a staging area (keyless, works via SSM).
    Use --key to fall back to direct SCP over SSM proxy.
    """
    check_aws_authentication(profile)

    if not os.path.exists(local_path):
        console.print(f"[red]Error: Local path '{local_path}' does not exist[/red]")
        raise typer.Exit(1)

    # Strip trailing slash so scp copies the directory itself, not its contents
    local_path = local_path.rstrip("/")

    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]
    cluster_name = cluster_name or cfg["cluster_name"]
    target = _resolve_target(headnode, machine_name, cluster_name, region, profile)

    default_remote_path = f"/home/{target.user}/{settings.paths.ws_upload_dir}/"
    dest_desc = (
        f"head node of cluster '{cluster_name}'"
        if target.target_type == "headnode"
        else f"workstation '{target.target_name}'"
    )

    if not remote_path:
        remote_path = default_remote_path

    console.print(f"[blue]Uploading to {dest_desc}: {local_path} -> {remote_path}[/blue]")

    if not target.instance_id:
        if target.target_type == "headnode":
            console.print(f"[red]Error: Could not get head node instance ID for cluster '{cluster_name}'[/red]")
        else:
            console.print(f"[red]Error: Workstation '{target.target_name}' not found or not running[/red]")
        raise typer.Exit(1)

    if key:
        try:
            if remote_path.endswith(f"{settings.paths.ws_upload_dir}/") or settings.paths.ws_upload_dir in remote_path:
                ssm_ssh_mkdir(target.user, target.instance_id, default_remote_path, region, profile, key_path=key)
            ssm_scp_upload(local_path, target.user, target.instance_id, remote_path, region, profile, key_path=key)
            console.print(f"[green]✓ Uploaded successfully to '{remote_path}'[/green]")
        except ClimorcError as e:
            console.print(f"[red]Error uploading: {e}[/red]")
            raise typer.Exit(1)
        return

    env = make_aws_env(profile, region)
    s3_bucket = get_aws_s3_bucket_from_cluster(cluster_name, region, profile)
    transfer_id = uuid.uuid4().hex[:12]
    s3_staging_prefix = f"s3://{s3_bucket}/_climorc_transfers/{transfer_id}"
    is_dir = os.path.isdir(local_path)
    basename = os.path.basename(local_path.rstrip("/"))
    s3_staging_path = f"{s3_staging_prefix}/{basename}"

    try:
        console.print("[blue]Uploading to S3 staging...[/blue]")
        s3_cp(local_path, s3_staging_path, region, env, recursive=is_dir)

        console.print("[blue]Copying from S3 staging to instance...[/blue]")
        recursive_flag = " --recursive" if is_dir else ""
        dest = remote_path
        # For directories, s3 cp --recursive copies contents, not the directory itself.
        # Append the directory name to the destination so the folder structure is preserved.
        if is_dir and dest.endswith("/"):
            dest_with_dir = f"{dest}{basename}/"
        elif is_dir:
            dest_with_dir = f"{dest}/{basename}/"
        else:
            dest_with_dir = dest
        chown_target = f"{remote_path}{basename}" if remote_path.endswith("/") else remote_path
        commands = [
            f"mkdir -p {dest_with_dir}" if is_dir else f"mkdir -p $(dirname {dest})",
            f'aws s3 cp "{s3_staging_path}" "{dest_with_dir}"{recursive_flag} --region {region}',
            f"chown -R {target.user}:{target.user} {chown_target}",
        ]
        command_id = ssm_send_shell_command(target.instance_id, commands, region, env)
        ssm_wait_for_command(command_id, target.instance_id, region, env)

        console.print(f"[green]✓ Uploaded successfully to '{remote_path}'[/green]")
    except ClimorcError as e:
        console.print(f"[red]Error uploading: {e}[/red]")
        raise typer.Exit(1)
    finally:
        with contextlib.suppress(ClimorcError):
            s3_rm(f"{s3_staging_prefix}/", region, env, recursive=True)


@app.command("setup-claude")
def aws_setup_claude_credentials(
    machine_name: str | None = typer.Argument(None, help="Name of workstation (defaults to USERNAME-ws)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (e.g., eu)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Copy Claude Code credentials from local machine to a workstation.

    This copies your local ~/.claude/.credentials.json to the remote workstation,
    allowing you to use Claude Code on the workstation with your account.
    """
    check_aws_authentication(profile)
    cfg = get_cluster_config(cluster)
    region = region or cfg["region"]

    target_machine = _resolve_machine_name(machine_name)

    local_creds_path = Path.home() / ".claude" / ".credentials.json"
    local_config_path = Path.home() / ".claude.json"
    if not local_creds_path.exists():
        console.print("[red]Error: No local Claude credentials found at ~/.claude/.credentials.json[/red]")
        console.print("[yellow]Please run 'claude' locally first to authenticate.[/yellow]")
        raise typer.Exit(1)

    env = make_aws_env(profile, region)

    instance_id = get_aws_workstation_instance_id(target_machine, region, profile)
    if not instance_id:
        console.print(f"[red]Error: Workstation '{target_machine}' not found or not running[/red]")
        raise typer.Exit(1)

    console.print(f"[blue]Copying Claude credentials and config to '{target_machine}'...[/blue]")

    creds_content = local_creds_path.read_text()
    creds_b64 = base64.b64encode(creds_content.encode()).decode()

    config_b64 = ""
    if local_config_path.exists():
        config_content = local_config_path.read_text()
        config_b64 = base64.b64encode(config_content.encode()).decode()

    commands = [
        "mkdir -p /home/ubuntu/.claude",
        f"echo '{creds_b64}' | base64 -d > /home/ubuntu/.claude/.credentials.json",
    ]
    if config_b64:
        commands.append(f"echo '{config_b64}' | base64 -d > /home/ubuntu/.claude.json")
        commands.append("chown ubuntu:ubuntu /home/ubuntu/.claude.json")
    commands.extend(
        [
            "chown -R ubuntu:ubuntu /home/ubuntu/.claude",
            "chmod 600 /home/ubuntu/.claude/.credentials.json",
        ]
    )

    try:
        command_id = ssm_send_shell_command(instance_id, commands, region, env)

        time.sleep(3)

        status = ssm_get_command_status(command_id, instance_id, region, env)

        if status == "Success":
            console.print(f"[green]✓ Claude credentials copied to '{target_machine}'[/green]")
            console.print("[blue]You can now SSH to the workstation and run 'claude'[/blue]")
        else:
            console.print(f"[yellow]Command status: {status}. Credentials may still be copying.[/yellow]")

    except ClimorcError as e:
        console.print(f"[red]Error copying credentials: {e}[/red]")
        raise typer.Exit(1)


def _aws_run_ws_remote_script(instance_id: str, script: str, region: str, profile: str, *, action: str) -> None:
    """Run a privileged bash script on an AWS workstation over SSM SSH and surface output."""
    b64 = base64.b64encode(script.encode()).decode()
    command = f"echo {b64} | base64 -d | sudo bash"
    result = ssm_ssh_remote_command(instance_id, AWS_DEFAULT_SSH_USER, command, region, profile)
    if result.stdout.strip():
        console.print(result.stdout.strip())
    if result.returncode != 0:
        if result.stderr.strip():
            console.print(f"[red]{result.stderr.strip()}[/red]")
        console.print(f"[red]Failed to {action} on '{instance_id}'.[/red]")
        raise typer.Exit(1)


def _aws_resolve_ws_instance(machine_name: str | None, region: str, profile: str) -> tuple[str, str]:
    """Resolve a running workstation to (machine_name, instance_id) or exit with an error."""
    if not check_ssm_plugin_installed():
        console.print("[red]Error: AWS SSM Session Manager plugin is not installed.[/red]")
        raise typer.Exit(1)
    machine = _resolve_machine_name(machine_name)
    instance_id = get_aws_workstation_instance_id(machine, region, profile)
    if not instance_id:
        console.print(f"[red]Error: Workstation '{machine}' not found or not running[/red]")
        raise typer.Exit(1)
    return machine, instance_id


@app.command("mount")
def aws_mount_bucket(
    bucket: str = typer.Argument(..., help="S3 bucket name to mount"),
    machine_name: str | None = typer.Argument(None, help="Workstation (defaults to USERNAME-ws)"),
    mount_dir: str | None = typer.Option(None, "--dir", help="Mount dir under home (defaults to the bucket name)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (for region)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Mount an S3 bucket on a running workstation.

    The mount is persisted in /etc/fstab, so it is remounted automatically every
    time the workstation starts. List mountable buckets with `ws list-buckets`.
    """
    check_aws_authentication(profile)
    region = region or get_cluster_config(cluster)["region"]
    mount_dir = mount_dir or bucket
    machine, instance_id = _aws_resolve_ws_instance(machine_name, region, profile)

    console.print(f"[blue]Mounting '{bucket}' at ~/{mount_dir} on '{machine}'...[/blue]")
    script = "set -e\n" + _aws_mount_block(bucket, mount_dir, required=True)
    _aws_run_ws_remote_script(instance_id, script, region, profile, action="mount bucket")
    console.print(f"[green]✓ Mounted '{bucket}' at ~/{mount_dir} (persists across restarts)[/green]")


@app.command("unmount")
def aws_unmount_bucket(
    bucket: str = typer.Argument(..., help="S3 bucket name to unmount"),
    machine_name: str | None = typer.Argument(None, help="Workstation (defaults to USERNAME-ws)"),
    mount_dir: str | None = typer.Option(None, "--dir", help="Mount dir under home (defaults to the bucket name)"),
    cluster: str | None = typer.Option(None, "--cluster", "-c", help="Cluster alias (for region)"),
    region: str | None = typer.Option(None, help="AWS region (overrides --cluster)"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Unmount an S3 bucket from a running workstation and remove its fstab entry."""
    check_aws_authentication(profile)
    region = region or get_cluster_config(cluster)["region"]
    mount_dir = mount_dir or bucket
    machine, instance_id = _aws_resolve_ws_instance(machine_name, region, profile)

    path = ws_mount_path(AWS_DEFAULT_SSH_USER, mount_dir)
    console.print(f"[blue]Unmounting ~/{mount_dir} on '{machine}'...[/blue]")
    script = "set -e\n" + build_unmount_block(path=path)
    _aws_run_ws_remote_script(instance_id, script, region, profile, action="unmount bucket")
    console.print(f"[green]✓ Unmounted ~/{mount_dir}[/green]")


@app.command("list-buckets")
def aws_list_buckets() -> None:
    """List known CESM buckets available to mount (the launch default is marked)."""
    default = settings.aws.ws_default_bucket
    table = Table(title="AWS CESM buckets")
    table.add_column("Bucket", style="cyan")
    table.add_column("Cluster")
    table.add_column("Default", justify="center")
    for alias, cfg in settings.aws.cluster_configs.items():
        bucket = cfg["s3_bucket"]
        table.add_row(bucket, alias, "✓" if bucket == default else "")
    console.print(table)
    console.print("[dim]Mount on a running workstation with: climorc aws ws mount <bucket>[/dim]")
