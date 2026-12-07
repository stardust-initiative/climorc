"""Tests for climorc.gcp.invoke_ssh — GCP SSH/SCP subprocess invocations."""

import subprocess

import pytest

from climorc.exceptions import ClimorcError
from tests.conftest import make_subprocess_result

# --- gcp_ssh_to_instance ---


def test_gcp_ssh_to_instance_calls_correct_command(mocker):
    from climorc.gcp.invoke_ssh import gcp_ssh_to_instance

    mock_run = mocker.patch("climorc.gcp.invoke_ssh.subprocess.run")
    gcp_ssh_to_instance("user", "test-vm", "europe-west4-b", "test-project")
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    assert args[:3] == ["gcloud", "compute", "ssh"]
    assert "user@test-vm" in args
    assert "--tunnel-through-iap" in args


def test_gcp_ssh_to_instance_raises_climorc_error(mocker):
    from climorc.gcp.invoke_ssh import gcp_ssh_to_instance

    mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises(ClimorcError):
        gcp_ssh_to_instance("user", "test-vm", "europe-west4-b", "test-project")


# --- gcp_scp_upload ---


def test_gcp_scp_upload_calls_correct_command(mocker):
    from climorc.gcp.invoke_ssh import gcp_scp_upload

    mock_run = mocker.patch("climorc.gcp.invoke_ssh.subprocess.run")
    gcp_scp_upload("/tmp/file.txt", "user", "test-vm", "/home/user/", "europe-west4-b", "test-project")
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    assert args[:3] == ["gcloud", "compute", "scp"]
    assert "--recurse" in args
    assert "/tmp/file.txt" in args
    assert "user@test-vm:/home/user/" in args
    assert "--tunnel-through-iap" in args


def test_gcp_scp_upload_raises_climorc_error(mocker):
    from climorc.gcp.invoke_ssh import gcp_scp_upload

    mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises(ClimorcError):
        gcp_scp_upload("/tmp/file.txt", "user", "test-vm", "/home/user/", "europe-west4-b", "test-project")


# --- gcp_scp_download ---


def test_gcp_scp_download_calls_correct_command(mocker):
    from climorc.gcp.invoke_ssh import gcp_scp_download

    mock_run = mocker.patch("climorc.gcp.invoke_ssh.subprocess.run")
    gcp_scp_download("user", "test-vm", "/home/user/data.nc", "/tmp/data.nc", "europe-west4-b", "test-project")
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    assert args[:3] == ["gcloud", "compute", "scp"]
    assert "--recurse" in args
    assert "user@test-vm:/home/user/data.nc" in args
    assert "/tmp/data.nc" in args
    assert "--tunnel-through-iap" in args


def test_gcp_scp_download_raises_climorc_error(mocker):
    from climorc.gcp.invoke_ssh import gcp_scp_download

    mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises(ClimorcError):
        gcp_scp_download("user", "test-vm", "/home/user/data.nc", "/tmp/data.nc", "europe-west4-b", "test-project")


# --- gcp_ssh_command ---


def test_gcp_ssh_command_calls_correct_command(mocker):
    from climorc.gcp.invoke_ssh import gcp_ssh_command

    mock_run = mocker.patch("climorc.gcp.invoke_ssh.subprocess.run")
    gcp_ssh_command("user", "test-vm", "mkdir -p /tmp/dir", "europe-west4-b", "test-project")
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    assert "--command=mkdir -p /tmp/dir" in args
    assert "--tunnel-through-iap" in args
    assert mock_run.call_args[1]["check"] is True
    assert mock_run.call_args[1]["capture_output"] is True


def test_gcp_ssh_command_raises_climorc_error(mocker):
    from climorc.gcp.invoke_ssh import gcp_ssh_command

    mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises(ClimorcError):
        gcp_ssh_command("user", "test-vm", "mkdir -p /tmp/dir", "europe-west4-b", "test-project")


# --- gcp_iap_ssh ---


def test_gcp_iap_ssh_calls_correct_command(mocker):
    from climorc.gcp.invoke_ssh import gcp_iap_ssh

    mock_run = mocker.patch("climorc.gcp.invoke_ssh.subprocess.run")
    gcp_iap_ssh("controller-0", "europe-west4-b", "test-project")
    mock_run.assert_called_once()
    args = mock_run.call_args[0][0]
    assert args[:3] == ["gcloud", "compute", "ssh"]
    assert "controller-0" in args
    assert "--tunnel-through-iap" in args


def test_gcp_iap_ssh_raises_climorc_error(mocker):
    from climorc.gcp.invoke_ssh import gcp_iap_ssh

    mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises(ClimorcError):
        gcp_iap_ssh("controller-0", "europe-west4-b", "test-project")


# --- gcp_iap_ssh_command ---


def test_gcp_iap_ssh_command_returns_result(mocker):
    from climorc.gcp.invoke_ssh import gcp_iap_ssh_command

    mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        return_value=make_subprocess_result(stdout="squeue output\n"),
    )
    result = gcp_iap_ssh_command("controller-0", "europe-west4-b", "test-project", "squeue")
    assert result.stdout == "squeue output\n"


def test_gcp_iap_ssh_command_passes_timeout(mocker):
    from climorc.gcp.invoke_ssh import gcp_iap_ssh_command

    mock_run = mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        return_value=make_subprocess_result(),
    )
    gcp_iap_ssh_command("controller-0", "europe-west4-b", "test-project", "squeue", timeout=60)
    assert mock_run.call_args[1]["timeout"] == 60


# --- gcp_open_vscode_remote ---


def test_gcp_open_vscode_remote_calls_correct_command(mocker):
    from climorc.gcp.invoke_ssh import gcp_open_vscode_remote

    mock_run = mocker.patch("climorc.gcp.invoke_ssh.subprocess.run")
    gcp_open_vscode_remote("ssh-remote+host", "/home/user")
    mock_run.assert_called_once_with(["code", "--folder-uri", "vscode-remote://ssh-remote+host/home/user"], check=True)


def test_gcp_open_vscode_remote_raises_climorc_error(mocker):
    from climorc.gcp.invoke_ssh import gcp_open_vscode_remote

    mocker.patch(
        "climorc.gcp.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "code"),
    )
    with pytest.raises(ClimorcError):
        gcp_open_vscode_remote("ssh-remote+host", "/home/user")


# --- gcp_ensure_iap_ssh_config ---


def test_gcp_ensure_iap_ssh_config_creates_dedicated_file(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b")

    climorc_config = tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME
    assert climorc_config.exists()
    content = climorc_config.read_text()
    assert "Host gcp-ws-test" in content
    assert "HostName test-vm" in content
    assert "start-iap-tunnel test-vm %p" in content
    assert "--project=test-project" in content
    assert "--zone=europe-west4-b" in content


def test_gcp_ensure_iap_ssh_config_sets_keepalives(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b")

    content = (tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME).read_text()
    # Frequent keepalives keep an idle IAP tunnel alive; a tolerant CountMax rides
    # out transient blips; relying on encrypted keepalives (TCPKeepAlive no) keeps
    # them working through the tunnel; a generous ConnectTimeout avoids failing a
    # slow cold start-iap-tunnel. A genuinely dead link lets VS Code reconnect.
    assert "ServerAliveInterval 30" in content
    assert "ServerAliveCountMax 6" in content
    assert "TCPKeepAlive no" in content
    assert "ConnectTimeout 30" in content


def test_gcp_ensure_iap_ssh_config_adds_include_to_main_config(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b")

    main_config = tmp_path / ".ssh" / "config"
    assert main_config.exists()
    content = main_config.read_text()
    assert f"Include {CLIMORC_SSH_CONFIG_NAME}" in content


def test_gcp_ensure_iap_ssh_config_does_not_duplicate_include(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws-test", "old-vm", "test-project", "europe-west4-b")
    gcp_ensure_iap_ssh_config("gcp-ws-test", "new-vm", "test-project", "europe-west4-b")

    main_config = tmp_path / ".ssh" / "config"
    content = main_config.read_text()
    assert content.count(f"Include {CLIMORC_SSH_CONFIG_NAME}") == 1


def test_gcp_ensure_iap_ssh_config_preserves_existing_main_config(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir(mode=0o700)
    (ssh_dir / "config").write_text("Host existing\n    HostName 1.2.3.4\n")

    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b")

    content = (ssh_dir / "config").read_text()
    assert "Host existing" in content
    assert f"Include {CLIMORC_SSH_CONFIG_NAME}" in content


def test_gcp_ensure_iap_ssh_config_includes_user(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b", user="ubuntu")

    content = (tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME).read_text()
    assert "User ubuntu" in content


def test_gcp_ensure_iap_ssh_config_uses_internal_ip(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b", internal_ip="10.0.0.5")

    content = (tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME).read_text()
    assert "HostName 10.0.0.5" in content
    assert "start-iap-tunnel test-vm %p" in content


def test_gcp_ensure_iap_ssh_config_keeps_other_hosts(tmp_path, mocker):
    """Writing one host used to drop every other; now each alias has its own block."""
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws-a", "a-vm", "test-project", "europe-west4-b")
    gcp_ensure_iap_ssh_config("gcp-ws-b", "b-vm", "test-project", "europe-west4-b")

    content = (tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME).read_text()
    assert "Host gcp-ws-a" in content and "a-vm" in content
    assert "Host gcp-ws-b" in content and "b-vm" in content


def test_gcp_ensure_iap_ssh_config_replaces_same_alias(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)
    gcp_ensure_iap_ssh_config("gcp-ws", "old-vm", "test-project", "europe-west4-b")
    gcp_ensure_iap_ssh_config("gcp-ws", "new-vm", "test-project", "europe-west4-b")

    content = (tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME).read_text()
    assert content.count("Host gcp-ws") == 1
    assert "new-vm" in content
    assert "old-vm" not in content


# --- gcp_ensure_iap_ssh_config WSL ---


def test_gcp_ensure_iap_ssh_config_wsl_writes_to_windows_home(tmp_path, mocker):
    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    win_home = tmp_path / "win_home"
    win_home.mkdir()

    mocker.patch("climorc.utils.is_wsl", return_value=True)
    mocker.patch("climorc.utils.get_windows_home", return_value=win_home)

    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b")

    climorc_config = win_home / ".ssh" / CLIMORC_SSH_CONFIG_NAME
    assert climorc_config.exists()
    content = climorc_config.read_text()
    assert "Host gcp-ws-test" in content
    assert "wsl.exe " in content and "gcloud compute start-iap-tunnel" in content
    assert "UserKnownHostsFile NUL" in content


def test_gcp_ensure_iap_ssh_config_wsl_fallback_to_home(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=True)
    mocker.patch("climorc.utils.get_windows_home", return_value=None)

    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b")

    climorc_config = tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME
    assert climorc_config.exists()
    content = climorc_config.read_text()
    assert "wsl.exe " in content and "gcloud compute start-iap-tunnel" in content
    assert "UserKnownHostsFile NUL" in content


def test_gcp_ensure_iap_ssh_config_non_wsl_uses_devnull(tmp_path, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import CLIMORC_SSH_CONFIG_NAME, gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    mocker.patch("climorc.utils.is_wsl", return_value=False)

    gcp_ensure_iap_ssh_config("gcp-ws-test", "test-vm", "test-project", "europe-west4-b")

    content = (tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME).read_text()
    assert "wsl.exe" not in content
    assert "UserKnownHostsFile /dev/null" in content
