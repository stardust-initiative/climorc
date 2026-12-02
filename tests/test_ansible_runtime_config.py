"""Exercise Ansible's config parser and callback without any cloud inventory."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from climorc.utils.paths import own_tool

ROOT = Path(__file__).resolve().parents[1]


def clean_env(tmp_path):
    # Exclude local overrides; do not inherit an unrelated ANSIBLE_CONFIG either.
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANSIBLE_")}
    env["ANSIBLE_LOCAL_TEMP"] = str(tmp_path / "ansible-tmp")
    return env


@pytest.mark.parametrize("directory", [".", "gcp/ansible", "aws/ansible", "shared/ansible"])
def test_user_collections_visible_without_local_overrides(tmp_path, directory):
    result = subprocess.run(
        [own_tool("ansible-config"), "dump", "--format", "json"],
        cwd=ROOT / directory,
        env=clean_env(tmp_path),
        capture_output=True,
        text=True,
        check=True,
    )
    config = {item["name"]: item["value"] for item in json.loads(result.stdout) if "name" in item}
    assert str(Path.home() / ".ansible/collections") in config["COLLECTIONS_PATHS"]
    assert str(ROOT / "shared/ansible/collections") in config["COLLECTIONS_PATHS"]


@pytest.mark.parametrize("directory", ["gcp/ansible", "aws/ansible", "shared/ansible"])
def test_builtin_callback_runs_without_environment_override(tmp_path, directory):
    play = tmp_path / "smoke.yml"
    play.write_text(
        "- hosts: localhost\n  gather_facts: false\n  tasks:\n"
        "    - ansible.builtin.debug:\n        msg: callback-ready\n"
    )
    result = subprocess.run(
        [own_tool("ansible-playbook"), "-i", "localhost,", "-c", "local", str(play)],
        cwd=ROOT / directory,
        env=clean_env(tmp_path),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "callback-ready" in result.stdout
