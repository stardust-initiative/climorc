"""SSH/SSM/IAP command builders."""

import subprocess
from pathlib import Path

from climorc.utils.ssh_config import write_host


def check_ssm_plugin_installed() -> bool:
    """Check if the AWS SSM Session Manager plugin is installed."""
    try:
        subprocess.run(
            ["session-manager-plugin", "--version"],
            capture_output=True,
            check=True,
        )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def ensure_ssm_ssh_config(host_alias: str, instance_id: str, user: str, region: str, profile: str) -> None:
    """Ensure an SSH config entry exists for SSM-based connection.

    The entry goes into ``~/.ssh/climorc_config`` (see :mod:`climorc.utils.ssh_config`),
    which ``~/.ssh/config`` includes; entries older versions wrote into ``~/.ssh/config``
    itself are moved there on the way.

    On WSL, writes to the Windows SSH config so VS Code (running on Windows) can find
    the host entry. The ProxyCommand is prefixed with ``wsl.exe`` so Windows SSH
    executes the ``aws`` CLI inside WSL.
    """
    from climorc.utils import get_windows_home, is_wsl

    wsl = is_wsl()
    if wsl:
        win_home = get_windows_home()
        ssh_config_path = (win_home / ".ssh" / "config") if win_home else (Path.home() / ".ssh" / "config")
    else:
        ssh_config_path = Path.home() / ".ssh" / "config"

    proxy_prefix = "wsl.exe " if wsl else ""
    known_hosts_file = "NUL" if wsl else "/dev/null"

    profile_flag = f" --profile {profile}" if profile else ""
    proxy_cmd = (
        f"{proxy_prefix}aws ssm start-session --target %h --document-name AWS-StartSSHSession "
        f"--parameters portNumber=%p --region {region}{profile_flag}"
    )
    write_host(
        ssh_config_path.parent,
        host_alias,
        [
            f"    HostName {instance_id}",
            f"    User {user}",
            f"    ProxyCommand {proxy_cmd}",
            "    StrictHostKeyChecking no",
            f"    UserKnownHostsFile {known_hosts_file}",
        ],
        private=not wsl,
    )
