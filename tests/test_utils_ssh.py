"""Tests for climorc.aws.ssh — SSH command builders and helpers."""

import subprocess

from climorc.aws.ssh import (
    check_ssm_plugin_installed,
    ensure_ssm_ssh_config,
)

# --- check_ssm_plugin_installed ---


def test_check_ssm_plugin_installed_true(mocker):
    mocker.patch("climorc.aws.ssh.subprocess.run")
    assert check_ssm_plugin_installed() is True


def test_check_ssm_plugin_installed_not_found(mocker):
    mocker.patch("climorc.aws.ssh.subprocess.run", side_effect=FileNotFoundError)
    assert check_ssm_plugin_installed() is False


def test_check_ssm_plugin_installed_error(mocker):
    mocker.patch(
        "climorc.aws.ssh.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "session-manager-plugin"),
    )
    assert check_ssm_plugin_installed() is False


# --- ensure_ssm_ssh_config ---


def test_ensure_ssm_ssh_config_creates_new(tmp_path, monkeypatch):
    monkeypatch.setattr("climorc.aws.ssh.Path.home", lambda: tmp_path)
    monkeypatch.setattr("climorc.utils.is_wsl", lambda: False)

    ensure_ssm_ssh_config("my-host", "i-123", "ubuntu", "eu-north-1", "acme")

    config_path = tmp_path / ".ssh" / "config"
    assert config_path.exists()
    content = config_path.read_text()
    assert "Host my-host" in content
    assert "i-123" in content
    assert "ubuntu" in content


def test_ensure_ssm_ssh_config_replaces_existing(tmp_path, monkeypatch):
    monkeypatch.setattr("climorc.aws.ssh.Path.home", lambda: tmp_path)
    monkeypatch.setattr("climorc.utils.is_wsl", lambda: False)
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir(mode=0o700)
    config_path = ssh_dir / "config"
    config_path.write_text("Host my-host\n    HostName i-old\n    User old-user\n\nHost other\n    HostName x\n")

    ensure_ssm_ssh_config("my-host", "i-new", "ubuntu", "eu-north-1", "acme")

    content = config_path.read_text()
    assert "i-old" not in content
    assert "i-new" in content
    assert "Host other" in content


def test_ensure_ssm_ssh_config_permissions(tmp_path, monkeypatch):
    monkeypatch.setattr("climorc.aws.ssh.Path.home", lambda: tmp_path)
    monkeypatch.setattr("climorc.utils.is_wsl", lambda: False)

    ensure_ssm_ssh_config("my-host", "i-123", "ubuntu", "eu-north-1", "acme")

    config_path = tmp_path / ".ssh" / "config"
    mode = config_path.stat().st_mode & 0o777
    assert mode == 0o600


# --- ensure_ssm_ssh_config WSL ---


def test_ensure_ssm_ssh_config_wsl_writes_to_windows_home(tmp_path, monkeypatch):
    """On WSL, config should be written to the Windows home SSH config."""
    win_home = tmp_path / "win_home"
    win_home.mkdir()

    monkeypatch.setattr("climorc.utils.is_wsl", lambda: True)
    monkeypatch.setattr("climorc.utils.get_windows_home", lambda: win_home)

    ensure_ssm_ssh_config("my-host", "i-123", "ubuntu", "eu-north-1", "acme")

    config_path = win_home / ".ssh" / "config"
    assert config_path.exists()
    content = config_path.read_text()
    assert "Host my-host" in content
    assert "wsl.exe aws ssm start-session" in content
    assert "UserKnownHostsFile NUL" in content


def test_ensure_ssm_ssh_config_wsl_fallback_to_home(tmp_path, monkeypatch):
    """On WSL with get_windows_home() returning None, fall back to Path.home()."""
    monkeypatch.setattr("climorc.aws.ssh.Path.home", lambda: tmp_path)
    monkeypatch.setattr("climorc.utils.is_wsl", lambda: True)
    monkeypatch.setattr("climorc.utils.get_windows_home", lambda: None)

    ensure_ssm_ssh_config("my-host", "i-123", "ubuntu", "eu-north-1", "acme")

    config_path = tmp_path / ".ssh" / "config"
    assert config_path.exists()
    content = config_path.read_text()
    assert "wsl.exe aws ssm start-session" in content
    assert "UserKnownHostsFile NUL" in content


def test_ensure_ssm_ssh_config_non_wsl_uses_devnull(tmp_path, monkeypatch):
    """On non-WSL, config should use /dev/null and no wsl.exe prefix."""
    monkeypatch.setattr("climorc.aws.ssh.Path.home", lambda: tmp_path)
    monkeypatch.setattr("climorc.utils.is_wsl", lambda: False)

    ensure_ssm_ssh_config("my-host", "i-123", "ubuntu", "eu-north-1", "acme")

    config_path = tmp_path / ".ssh" / "config"
    content = config_path.read_text()
    assert "wsl.exe" not in content
    assert "UserKnownHostsFile /dev/null" in content
