"""Tests for climorc.utils.__init__ — is_wsl, get_windows_home."""

import subprocess
from collections import namedtuple
from pathlib import Path

from climorc.utils import get_windows_home, is_wsl

# --- is_wsl ---


def test_is_wsl_true(monkeypatch):
    UnameResult = namedtuple("uname_result", ["system", "node", "release", "version", "machine"])
    fake = UnameResult("Linux", "host", "5.15.0-1-microsoft-standard-WSL2", "#1", "x86_64")
    monkeypatch.setattr("climorc.utils.platform.uname", lambda: fake)
    assert is_wsl() is True


def test_is_wsl_false(monkeypatch):
    UnameResult = namedtuple("uname_result", ["system", "node", "release", "version", "machine"])
    fake = UnameResult("Linux", "host", "6.17.0-14-generic", "#1", "x86_64")
    monkeypatch.setattr("climorc.utils.platform.uname", lambda: fake)
    assert is_wsl() is False


def test_is_wsl_exception(monkeypatch):
    monkeypatch.setattr("climorc.utils.platform.uname", lambda: (_ for _ in ()).throw(RuntimeError("fail")))
    assert is_wsl() is False


# --- get_windows_home ---


def test_get_windows_home_success(monkeypatch):
    def mock_run(cmd, **kwargs):
        if cmd[0] == "cmd.exe":
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="C:\\Users\\testuser\r\n", stderr="")
        if cmd[0] == "wslpath":
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="/mnt/c/Users/testuser\n", stderr="")
        raise FileNotFoundError

    monkeypatch.setattr("climorc.utils.subprocess.run", mock_run)
    result = get_windows_home()
    assert result == Path("/mnt/c/Users/testuser")


def test_get_windows_home_cmd_fails(monkeypatch):
    monkeypatch.setattr("climorc.utils.subprocess.run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError))
    result = get_windows_home()
    assert result is None


def test_get_windows_home_unexpanded_variable(monkeypatch):
    def mock_run(cmd, **kwargs):
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="%USERPROFILE%\n", stderr="")

    monkeypatch.setattr("climorc.utils.subprocess.run", mock_run)
    result = get_windows_home()
    assert result is None
