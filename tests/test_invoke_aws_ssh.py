"""Tests for climorc.aws.invoke_ssh — AWS SSH/SSM/SCP subprocess invocations."""

import subprocess

import pytest

from climorc.exceptions import ClimorcError
from tests.conftest import make_subprocess_result

# --- ssh_to_host ---


def test_ssh_to_host_calls_subprocess(mocker):
    from climorc.aws.invoke_ssh import ssh_to_host

    mock_run = mocker.patch("climorc.aws.invoke_ssh.subprocess.run")
    ssh_to_host(["ssh", "user@host"])
    mock_run.assert_called_once_with(["ssh", "user@host"], check=True)


def test_ssh_to_host_raises_climorc_error(mocker):
    from climorc.aws.invoke_ssh import ssh_to_host

    mocker.patch(
        "climorc.aws.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "ssh"),
    )
    with pytest.raises(ClimorcError):
        ssh_to_host(["ssh", "user@host"])


# --- ssm_start_session ---


def test_ssm_start_session_calls_correct_command(mocker):
    from climorc.aws.invoke_ssh import ssm_start_session

    mock_run = mocker.patch("climorc.aws.invoke_ssh.subprocess.run")
    ssm_start_session("i-abc123", "eu-north-1", "acme")
    mock_run.assert_called_once_with(
        [
            "aws",
            "ssm",
            "start-session",
            "--target",
            "i-abc123",
            "--region",
            "eu-north-1",
            "--profile",
            "acme",
        ],
        check=True,
    )


def test_ssm_start_session_raises_climorc_error(mocker):
    from climorc.aws.invoke_ssh import ssm_start_session

    mocker.patch(
        "climorc.aws.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError):
        ssm_start_session("i-abc123", "eu-north-1", "acme")


def test_ssm_start_session_empty_profile_omits_flag(mocker):
    """A workstation using its instance role passes no --profile."""
    from climorc.aws.invoke_ssh import ssm_start_session

    mock_run = mocker.patch("climorc.aws.invoke_ssh.subprocess.run")
    ssm_start_session("i-abc123", "eu-north-1", "")
    cmd = mock_run.call_args.args[0]
    assert "--profile" not in cmd
    assert cmd == ["aws", "ssm", "start-session", "--target", "i-abc123", "--region", "eu-north-1"]


# --- ssm_proxy_command ---


def test_ssm_proxy_command_includes_profile():
    from climorc.aws.invoke_ssh import ssm_proxy_command

    cmd = ssm_proxy_command("eu-north-1", "acme")
    assert "--region eu-north-1" in cmd
    assert "--profile acme" in cmd


def test_ssm_proxy_command_empty_profile_omits_flag():
    from climorc.aws.invoke_ssh import ssm_proxy_command

    cmd = ssm_proxy_command("eu-north-1", "")
    assert "--region eu-north-1" in cmd
    assert "--profile" not in cmd


# --- open_vscode_remote ---


def test_open_vscode_remote_calls_correct_command(mocker):
    from climorc.aws.invoke_ssh import open_vscode_remote

    mock_run = mocker.patch("climorc.aws.invoke_ssh.subprocess.run")
    open_vscode_remote("ssh-remote+host", "/home/user")
    mock_run.assert_called_once_with(["code", "--folder-uri", "vscode-remote://ssh-remote+host/home/user"], check=True)


def test_open_vscode_remote_raises_climorc_error(mocker):
    from climorc.aws.invoke_ssh import open_vscode_remote

    mocker.patch(
        "climorc.aws.invoke_ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "code"),
    )
    with pytest.raises(ClimorcError):
        open_vscode_remote("ssh-remote+host", "/home/user")


# --- ssm_ssh_remote_command ---


def test_ssm_ssh_remote_command_returns_result(mocker):
    from climorc.aws.invoke_ssh import ssm_ssh_remote_command

    mocker.patch(
        "climorc.aws.invoke_ssh.subprocess.run",
        return_value=make_subprocess_result(stdout="job list\n"),
    )
    result = ssm_ssh_remote_command("i-abc123", "ubuntu", "squeue", "eu-north-1", "acme")
    assert result.stdout == "job list\n"
