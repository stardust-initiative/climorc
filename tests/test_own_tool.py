"""Tests for resolving executables that ship as climorc's own dependencies.

``pcluster`` and ``ansible-playbook`` are climorc dependencies, installed beside
the interpreter rather than on ``$PATH``. Invoking them by bare name worked only
from an activated environment, so every AWS head-node lookup and the Ansible
config layer on both clouds died with a ``FileNotFoundError`` traceback when
climorc was run as an installed tool.
"""

import os
import sys
from pathlib import Path

import pytest

from climorc.common.lifecycle import ansible_playbook_cmd
from climorc.exceptions import ClimorcError
from climorc.utils.paths import own_tool


def test_prefers_the_executable_beside_the_interpreter(tmp_path, monkeypatch):
    """Even when a same-named binary is earlier on PATH, climorc's own copy wins —
    otherwise a stray `pcluster` on PATH silently shadows the pinned dependency."""
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    ours = venv_bin / "faketool"
    ours.write_text("#!/bin/sh\n")
    ours.chmod(0o755)

    decoy_dir = tmp_path / "decoy"
    decoy_dir.mkdir()
    decoy = decoy_dir / "faketool"
    decoy.write_text("#!/bin/sh\n")
    decoy.chmod(0o755)

    monkeypatch.setattr(sys, "executable", str(venv_bin / "python"))
    monkeypatch.setenv("PATH", str(decoy_dir))

    assert own_tool("faketool") == str(ours)


def test_falls_back_to_path(tmp_path, monkeypatch):
    """A deliberately-installed copy elsewhere still works."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    tool = elsewhere / "faketool"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)

    monkeypatch.setattr(sys, "executable", str(tmp_path / "empty" / "python"))
    monkeypatch.setenv("PATH", str(elsewhere))

    assert own_tool("faketool") == str(tool)


def test_missing_tool_explains_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "empty" / "python"))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing-here"))

    with pytest.raises(ClimorcError, match="climorc dependency"):
        own_tool("faketool")


@pytest.mark.parametrize("tool", ["pcluster", "ansible-playbook"])
def test_climorc_owned_tools_resolve_in_this_environment(tool):
    resolved = Path(own_tool(tool))
    assert resolved.is_file()
    assert os.access(resolved, os.X_OK)


def test_ansible_playbook_cmd_uses_an_absolute_executable(tmp_path):
    """It used to be ``uv run ansible-playbook``, which needs a uv project in the
    current directory — absent in a config repo, so the command could not start."""
    argv = ansible_playbook_cmd(tmp_path / "inventory.yml")
    assert Path(argv[0]).is_absolute()
    assert Path(argv[0]).name == "ansible-playbook"
    assert "uv" not in argv
    assert argv[1:3] == ["-i", str(tmp_path / "inventory.yml")]
