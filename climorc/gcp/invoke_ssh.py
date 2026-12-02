"""GCP SSH/SCP subprocess invocations."""

import subprocess
import time
from pathlib import Path

from climorc.exceptions import ClimorcError


def _wsl_to_win_path(path: Path) -> str:
    """Convert a WSL filesystem path to a Windows-native path (e.g. C:\\Users\\...)."""
    try:
        result = subprocess.run(
            ["wslpath", "-w", str(path)],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.stdout.strip()
    except Exception:
        return str(path)


def gcp_refresh_ssh_key(instance_name: str, zone: str, project_id: str, user: str | None = None) -> None:
    """Add the gcloud SSH public key to instance metadata permanently.

    ``gcloud compute ssh`` pushes temporary keys that expire after ~5 minutes.
    Instead, this reads ``~/.ssh/google_compute_engine.pub`` (creating the
    key pair via ``gcloud compute ssh`` if it doesn't exist) and adds it to
    the instance's ``ssh-keys`` metadata so the key never expires.  Existing
    keys in the metadata are preserved.
    """
    key_path = Path.home() / ".ssh" / "google_compute_engine"
    pub_path = key_path.with_suffix(".pub")

    # Generate the key pair if it doesn't exist by running a quick gcloud ssh
    if not key_path.exists():
        target = f"{user}@{instance_name}" if user else instance_name
        try:
            subprocess.run(
                [
                    "gcloud",
                    "compute",
                    "ssh",
                    target,
                    f"--zone={zone}",
                    f"--project={project_id}",
                    "--tunnel-through-iap",
                    "--command=true",
                ],
                check=True,
            )
        except subprocess.CalledProcessError as e:
            raise ClimorcError(f"Failed to generate SSH key on '{instance_name}': {e}") from e
        # Key was pushed temporarily by gcloud; we'll now push it permanently below.

    if not pub_path.exists():
        raise ClimorcError(f"SSH public key not found at {pub_path}")

    pub_key = pub_path.read_text().strip()
    ssh_user = user or subprocess.run(["whoami"], capture_output=True, text=True).stdout.strip()
    new_entry = f"{ssh_user}:{pub_key}"

    # Read existing ssh-keys metadata from the instance
    result = subprocess.run(
        [
            "gcloud",
            "compute",
            "instances",
            "describe",
            instance_name,
            f"--zone={zone}",
            f"--project={project_id}",
            "--format=value(metadata.items[key='ssh-keys'].value)",
        ],
        capture_output=True,
        text=True,
    )
    existing_keys = result.stdout.strip()

    # Only update if our key isn't already there
    if pub_key in existing_keys:
        return

    updated_keys = f"{existing_keys}\n{new_entry}" if existing_keys else new_entry

    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "add-metadata",
                instance_name,
                f"--zone={zone}",
                f"--project={project_id}",
                f"--metadata=ssh-keys={updated_keys}",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to add SSH key to instance metadata for '{instance_name}': {e}") from e


def gcp_verify_ssh_connection(
    instance_name: str, zone: str, project_id: str, user: str | None = None, retries: int = 5, delay: float = 3.0
) -> None:
    """Verify SSH connectivity via IAP tunnel, retrying on failure.

    After ``gcp_refresh_ssh_key`` adds the key to instance metadata, the GCP
    guest agent needs a moment to pick it up and add it to
    ``authorized_keys``.  This function tests the connection with retries to
    allow for propagation delay.
    """
    target = f"{user}@{instance_name}" if user else instance_name
    for attempt in range(retries):
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "ssh",
                target,
                f"--zone={zone}",
                f"--project={project_id}",
                "--tunnel-through-iap",
                "--command=true",
                "--ssh-flag=-o ConnectTimeout=10",
            ],
            capture_output=True,
        )
        if result.returncode == 0:
            return
        if attempt < retries - 1:
            time.sleep(delay)
    raise ClimorcError(f"SSH connection to '{instance_name}' failed after {retries} attempts")


def gcp_ssh_to_instance(user: str, machine_name: str, zone: str, project_id: str) -> None:
    """SSH into a GCP instance via gcloud with IAP tunnel."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "ssh",
                f"{user}@{machine_name}",
                f"--zone={zone}",
                f"--project={project_id}",
                "--tunnel-through-iap",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SSH connection to '{machine_name}' failed: {e}") from e


def gcp_scp_upload(source: str, user: str, machine_name: str, dest_path: str, zone: str, project_id: str) -> None:
    """Upload a file/directory via gcloud SCP with IAP tunnel."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "scp",
                "--recurse",
                source,
                f"{user}@{machine_name}:{dest_path}",
                f"--zone={zone}",
                f"--project={project_id}",
                "--tunnel-through-iap",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SCP upload to '{machine_name}' failed: {e}") from e


def gcp_scp_download(
    user: str, machine_name: str, remote_path: str, local_path: str, zone: str, project_id: str
) -> None:
    """Download a file/directory via gcloud SCP with IAP tunnel."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "scp",
                "--recurse",
                f"{user}@{machine_name}:{remote_path}",
                local_path,
                f"--zone={zone}",
                f"--project={project_id}",
                "--tunnel-through-iap",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SCP download from '{machine_name}' failed: {e}") from e


def gcp_ssh_command(user: str, machine_name: str, command: str, zone: str, project_id: str) -> None:
    """Run a command on a GCP instance via gcloud SSH with IAP tunnel."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "ssh",
                f"{user}@{machine_name}",
                f"--zone={zone}",
                f"--project={project_id}",
                "--tunnel-through-iap",
                f"--command={command}",
            ],
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"SSH command on '{machine_name}' failed: {e}") from e


def gcp_ssh_command_result(
    user: str, machine_name: str, command: str, zone: str, project_id: str
) -> subprocess.CompletedProcess:
    """Run a command on a GCP instance via gcloud SSH (IAP) and return the result.

    Unlike ``gcp_ssh_command``, this does not raise on a non-zero exit — the
    caller inspects ``returncode``/``stdout``/``stderr`` to surface remote output.
    """
    return subprocess.run(
        [
            "gcloud",
            "compute",
            "ssh",
            f"{user}@{machine_name}",
            f"--zone={zone}",
            f"--project={project_id}",
            "--tunnel-through-iap",
            f"--command={command}",
        ],
        capture_output=True,
        text=True,
    )


def gcp_iap_ssh(target: str, zone: str, project_id: str, command: str | None = None) -> int:
    """SSH to a GCP instance via IAP tunnel; run ``command`` if given.

    ``target`` is anything gcloud accepts as an instance: a bare name (cluster
    controller) or ``user@name`` (a workstation, which has real user accounts).

    Output is inherited rather than captured, so a long-running remote command
    streams as it goes, and the remote exit status is returned for the caller to
    propagate. (:func:`gcp_iap_ssh_command` is the capturing variant, for callers
    that need to parse the output.)
    """
    cmd = [
        "gcloud",
        "compute",
        "ssh",
        target,
        f"--zone={zone}",
        f"--project={project_id}",
        "--tunnel-through-iap",
    ]
    if command:
        cmd.append(f"--command={command}")
    try:
        # A failing *remote* command is a result to report, not a climorc error, so
        # only a failure to establish the session raises.
        return subprocess.run(cmd, check=command is None).returncode
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"IAP SSH to '{target}' failed: {e}") from e


def gcp_iap_ssh_command(
    controller_node: str, zone: str, project_id: str, command: str, timeout: int | None = None
) -> subprocess.CompletedProcess:
    """Run a command on a GCP instance via IAP tunnel SSH and return the result."""
    return subprocess.run(
        [
            "gcloud",
            "compute",
            "ssh",
            controller_node,
            f"--zone={zone}",
            f"--project={project_id}",
            "--tunnel-through-iap",
            f"--command={command}",
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def gcp_open_vscode_remote(remote_host: str, remote_path: str) -> None:
    """Open VS Code with a remote connection."""
    folder_uri = f"vscode-remote://{remote_host}{remote_path}"
    try:
        subprocess.run(["code", "--folder-uri", folder_uri], check=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to open VS Code: {e}") from e


def gcp_iap_scp_upload(source: str, controller_node: str, dest_path: str, zone: str, project_id: str) -> None:
    """Upload a file/directory to cluster controller via IAP tunnel."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "scp",
                "--recurse",
                source,
                f"{controller_node}:{dest_path}",
                f"--zone={zone}",
                f"--project={project_id}",
                "--tunnel-through-iap",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"IAP SCP upload to '{controller_node}' failed: {e}") from e


def gcp_iap_scp_download(controller_node: str, remote_path: str, local_path: str, zone: str, project_id: str) -> None:
    """Download a file/directory from cluster controller via IAP tunnel."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "scp",
                "--recurse",
                f"{controller_node}:{remote_path}",
                local_path,
                f"--zone={zone}",
                f"--project={project_id}",
                "--tunnel-through-iap",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"IAP SCP download from '{controller_node}' failed: {e}") from e


CLIMORC_SSH_CONFIG_NAME = "climorc_config"


def gcp_ensure_iap_ssh_config(
    host_alias: str,
    instance_name: str,
    project_id: str,
    zone: str,
    user: str | None = None,
    internal_ip: str | None = None,
) -> None:
    """Write a dedicated SSH config file for IAP tunnel to enable VS Code Remote SSH.

    Writes ``~/.ssh/climorc_config`` (fully overwritten each invocation) and ensures
    ``~/.ssh/config`` contains an ``Include climorc_config`` directive so the SSH
    client picks up the entry.

    On WSL, writes to the Windows SSH directory so VS Code (running on Windows) can
    find the host entry.  The ProxyCommand is prefixed with ``wsl.exe`` so Windows
    SSH executes ``gcloud`` inside WSL.

    When ``internal_ip`` is provided it is used as the ``HostName`` so that the SSH
    client does not attempt to DNS-resolve the GCP instance name.  The instance name
    is always passed directly to ``gcloud compute start-iap-tunnel`` in the
    ProxyCommand.
    """
    import shutil
    from pathlib import Path

    from climorc.utils import get_windows_home, is_wsl

    wsl = is_wsl()
    if wsl:
        win_home = get_windows_home()
        ssh_dir = (win_home / ".ssh") if win_home else (Path.home() / ".ssh")
    else:
        ssh_dir = Path.home() / ".ssh"
    ssh_dir.mkdir(mode=0o700, exist_ok=True)

    climorc_config_path = ssh_dir / CLIMORC_SSH_CONFIG_NAME
    main_config_path = ssh_dir / "config"

    proxy_prefix = "wsl.exe " if wsl else ""
    known_hosts_file = "NUL" if wsl else "/dev/null"

    hostname = internal_ip or instance_name

    # On WSL, copy gcloud SSH key to Windows SSH directory so VS Code can find it.
    # gcloud compute ssh stores keys in WSL's ~/.ssh/, but Windows OpenSSH needs
    # them in the Windows user's ~/.ssh/ directory.
    identity_line = ""
    gcloud_key = Path.home() / ".ssh" / "google_compute_engine"
    if wsl and gcloud_key.exists():
        win_key = ssh_dir / "google_compute_engine"
        win_pub = ssh_dir / "google_compute_engine.pub"
        shutil.copyfile(gcloud_key, win_key)
        gcloud_pub = gcloud_key.with_suffix(".pub")
        if gcloud_pub.exists():
            shutil.copyfile(gcloud_pub, win_pub)
        # Convert WSL path to Windows path for Windows OpenSSH
        win_key_path = _wsl_to_win_path(win_key)
        identity_line = f"    IdentityFile {win_key_path}\n"
    elif not wsl and gcloud_key.exists():
        identity_line = f"    IdentityFile {gcloud_key}\n"

    # Resolve full path to gcloud so ProxyCommand works in non-login shells
    # (e.g., Windows OpenSSH → wsl.exe executes without .bashrc/.profile)
    gcloud_bin = shutil.which("gcloud") or "gcloud"
    proxy_cmd = (
        f"{proxy_prefix}{gcloud_bin} compute start-iap-tunnel {instance_name} %p"
        f" --listen-on-stdin --project={project_id} --zone={zone}"
    )
    user_line = f"    User {user}\n" if user else ""
    entry = (
        f"# Auto-generated by climorc — do not edit\n"
        f"Host {host_alias}\n"
        f"    HostName {hostname}\n"
        f"{user_line}"
        f"{identity_line}"
        f"    ProxyCommand {proxy_cmd}\n"
        f"    StrictHostKeyChecking no\n"
        f"    UserKnownHostsFile {known_hosts_file}\n"
        # Application-level keepalives sent every 30s keep an otherwise-idle IAP
        # tunnel (and any NAT/firewall on the path) from timing out, so the
        # connection stays up. CountMax 6 tolerates ~3 min of unresponsiveness
        # before giving up, riding out transient network blips instead of
        # dropping on a brief hiccup. When the link is genuinely dead (e.g.
        # gcloud auth/session expiry), the session ends and VS Code Remote-SSH
        # re-runs the ProxyCommand to reconnect with fresh creds instead of
        # hanging. TCPKeepAlive is disabled so we rely solely on these encrypted
        # keepalives, which traverse the IAP tunnel reliably (TCP-level ones only
        # cover the local→proxy hop). ConnectTimeout is generous: a cold
        # start-iap-tunnel (gcloud auth, tunnel setup, plus wsl.exe spin-up on
        # WSL) can take a while, and we'd rather wait than fail the first connect.
        f"    ServerAliveInterval 30\n"
        f"    ServerAliveCountMax 6\n"
        f"    TCPKeepAlive no\n"
        f"    ConnectTimeout 30\n"
    )

    # Overwrite the dedicated climorc config file
    climorc_config_path.write_text(entry)
    if not wsl:
        climorc_config_path.chmod(0o600)

    # Ensure main config includes the climorc config
    include_line = f"Include {CLIMORC_SSH_CONFIG_NAME}"
    if main_config_path.exists():
        content = main_config_path.read_text()
        if include_line not in content:
            content = include_line + "\n\n" + content
            main_config_path.write_text(content)
    else:
        main_config_path.write_text(include_line + "\n")
        if not wsl:
            main_config_path.chmod(0o600)
