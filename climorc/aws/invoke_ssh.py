"""AWS SSH/SSM/SCP subprocess invocations."""

import subprocess

from climorc.exceptions import ClimorcError


def ssm_proxy_command(region: str, profile: str) -> str:
    """Build the SSM ProxyCommand string used for SSH/SCP over Session Manager.

    An empty ``profile`` omits ``--profile`` so the aws CLI falls back to the default
    credential chain (e.g. the EC2 instance role on an analysis workstation).
    """
    cmd = (
        "aws ssm start-session --target %h --document-name AWS-StartSSHSession "
        f"--parameters portNumber=%p --region {region}"
    )
    if profile:
        cmd += f" --profile {profile}"
    return cmd


def ssh_to_host(ssh_cmd: list[str]) -> None:
    """Run an SSH command (interactive session)."""
    try:
        subprocess.run(ssh_cmd, check=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SSH connection failed: {e}") from e


def ssm_start_session(instance_id: str, region: str, profile: str) -> None:
    """Start an interactive SSM session.

    Interactive only: the AWS-StartInteractiveCommand document, which would run a
    one-off command over this same transport, requires a TTY and dies with
    "Cannot perform start session: EOF" when stdin is not one — useless for the
    scripted case. Non-interactive commands go over the SSM ssh proxy instead
    (:func:`ssm_ssh_remote_command`), which is what `cesm status` already uses.
    """
    cmd = ["aws", "ssm", "start-session", "--target", instance_id, "--region", region]
    if profile:
        cmd += ["--profile", profile]
    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SSM session failed for '{instance_id}': {e}") from e


def open_vscode_remote(remote_host: str, remote_path: str) -> None:
    """Open VS Code with a remote connection."""
    folder_uri = f"vscode-remote://{remote_host}{remote_path}"
    try:
        subprocess.run(["code", "--folder-uri", folder_uri], check=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to open VS Code: {e}") from e


def ssm_scp_upload(
    source: str, user: str, instance_id: str, dest_path: str, region: str, profile: str, key_path: str | None = None
) -> None:
    """Upload a file/directory via SCP over SSM proxy."""
    proxy_cmd = ssm_proxy_command(region, profile)
    try:
        scp_cmd = [
            "scp",
            "-r",
            "-o",
            f"ProxyCommand={proxy_cmd}",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
        ]
        if key_path:
            scp_cmd.extend(["-i", key_path])
        scp_cmd.extend([source, f"{user}@{instance_id}:{dest_path}"])
        subprocess.run(scp_cmd, check=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SSM SCP upload failed: {e}") from e


def ssm_scp_download(
    user: str,
    instance_id: str,
    remote_path: str,
    local_path: str,
    region: str,
    profile: str,
    key_path: str | None = None,
) -> None:
    """Download a file/directory via SCP over SSM proxy."""
    proxy_cmd = ssm_proxy_command(region, profile)
    try:
        scp_cmd = [
            "scp",
            "-r",
            "-o",
            f"ProxyCommand={proxy_cmd}",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
        ]
        if key_path:
            scp_cmd.extend(["-i", key_path])
        scp_cmd.extend([f"{user}@{instance_id}:{remote_path}", local_path])
        subprocess.run(scp_cmd, check=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SSM SCP download failed: {e}") from e


def ssm_ssh_mkdir(
    user: str, instance_id: str, path: str, region: str, profile: str, key_path: str | None = None
) -> None:
    """Create a directory on a remote host via SSH over SSM proxy."""
    proxy_cmd = ssm_proxy_command(region, profile)
    try:
        mkdir_cmd = [
            "ssh",
            "-o",
            f"ProxyCommand={proxy_cmd}",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
        ]
        if key_path:
            mkdir_cmd.extend(["-i", key_path])
        mkdir_cmd.extend([f"{user}@{instance_id}", f"mkdir -p {path}"])
        subprocess.run(mkdir_cmd, check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SSM SSH mkdir failed: {e}") from e


def ssm_ssh_remote_command(
    instance_id: str,
    user: str,
    command: str,
    region: str,
    profile: str,
    timeout: int | None = None,
    capture: bool = True,
) -> subprocess.CompletedProcess:
    """Run a command on a remote host via SSM SSH proxy and return the result.

    ``capture=False`` inherits stdout/stderr instead, so a user-facing command
    streams as it runs; callers that need to parse the output keep the default.
    """
    proxy_cmd = ssm_proxy_command(region, profile)
    ssh_cmd = [
        "ssh",
        "-o",
        f"ProxyCommand={proxy_cmd}",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        "ConnectTimeout=30",
        f"{user}@{instance_id}",
        command,
    ]
    return subprocess.run(ssh_cmd, capture_output=capture, text=True, timeout=timeout)
