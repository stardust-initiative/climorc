"""An installed climorc must be able to configure a cluster.

Three gaps let ``cluster deploy`` report success while the Ansible layer configured
nothing: no Ansible collections were installed (``ansible-core`` ships none, and only
CI and a hand-run ``ansible-galaxy`` in a checkout ever installed them), the GCP
inventory plugin's Python libraries were dev-only dependencies, and a play whose
inventory yields no hosts exits 0.
"""

import shutil
import subprocess
import tomllib
from unittest.mock import patch

import pytest

from climorc import doctor
from climorc.common.lifecycle import ansible_playbook_cmd
from climorc.utils import galaxy
from climorc.utils.paths import tool_root
from climorc.utils.run import climorc_env


@pytest.fixture
def collections_dir(tmp_path, monkeypatch):
    """A single, empty collections directory in place of the machine's real ones."""
    root = tmp_path / "collections"
    root.mkdir()
    monkeypatch.setattr(galaxy, "search_path", lambda: [root])
    return root


def _install(root, name):
    ns, coll = name.split(".")
    d = root / "ansible_collections" / ns / coll
    d.mkdir(parents=True)
    (d / "MANIFEST.json").write_text("{}")


def test_the_gcp_and_aws_inventory_plugins_are_required():
    assert {"google.cloud", "amazon.aws"} <= set(galaxy.required())


def test_missing_lists_what_is_not_installed(collections_dir):
    _install(collections_dir, "google.cloud")
    absent = galaxy.missing()
    assert "google.cloud" not in absent
    assert "amazon.aws" in absent


def test_ensure_installs_into_the_user_dir_only_when_something_is_missing(collections_dir):
    with patch("climorc.utils.galaxy.run") as run:
        galaxy.ensure_collections()
    argv = run.call_args.args[0]
    assert argv[1:4] == ["collection", "install", "-r"]
    assert argv[4] == str(tool_root() / galaxy.REQUIREMENTS)
    assert argv[-2:] == ["-p", str(galaxy.user_dir())]

    for name in galaxy.required():
        _install(collections_dir, name)
    with patch("climorc.utils.galaxy.run") as run:
        galaxy.ensure_collections()
    run.assert_not_called()


def test_user_dir_is_on_every_ansible_cfg_collections_path():
    """Collections installed there must be found by the playbooks climorc runs."""
    for cfg in ("gcp/ansible/ansible.cfg", "aws/ansible/ansible.cfg"):
        assert "~/.ansible/collections" in (tool_root() / cfg).read_text(), cfg


def test_the_inventory_plugin_libraries_are_runtime_dependencies():
    deps = tomllib.loads((tool_root() / "pyproject.toml").read_text())["project"]["dependencies"]
    names = {d.split(">")[0].split("<")[0].split("=")[0].strip() for d in deps}
    assert {"google-auth", "requests", "ansible-core"} <= names


# --- a play that matches no host is an error -----------------------------------


def test_playbook_is_limited_to_the_group_it_targets():
    argv = ansible_playbook_cmd(tool_root() / "inv.yml", hosts="controller")
    assert argv[-2:] == ["--limit", "controller"]


def test_an_unparsable_inventory_is_fatal():
    assert climorc_env()["ANSIBLE_INVENTORY_UNPARSED_FAILED"] == "True"


def test_an_operator_setting_for_unparsed_inventory_wins(monkeypatch):
    monkeypatch.setenv("ANSIBLE_INVENTORY_UNPARSED_FAILED", "False")
    assert climorc_env()["ANSIBLE_INVENTORY_UNPARSED_FAILED"] == "False"


@pytest.mark.parametrize("cloud,group", [("gcp", "controller"), ("aws", "head_node")])
def test_configure_installs_collections_then_limits_to_the_playbook_group(cloud, group, tmp_path):
    module = __import__(f"climorc.{cloud}.cluster", fromlist=["_run_configure"])
    order = []
    with (
        patch.object(module, "ansible_inventory", return_value=tmp_path / "inv.yml"),
        patch.object(module, "ensure_collections", side_effect=lambda: order.append("collections")),
        patch.object(module, "run", side_effect=lambda argv, **_: order.append(argv)),
    ):
        module._run_configure({"cluster_name": "c", "project": "p"})
    assert order[0] == "collections"
    assert order[1][order[1].index("--limit") + 1] == group
    # The group named is the one the playbook actually targets.
    assert f"hosts: {group}" in (tool_root() / cloud / "ansible" / "playbooks" / "site.yml").read_text()


@pytest.mark.skipif(not shutil.which("ansible-playbook"), reason="ansible-playbook not installed")
def test_ansible_really_fails_when_no_host_matches(tmp_path):
    """The behaviour the two guards rely on, checked against real Ansible."""
    (tmp_path / "pb.yml").write_text("- hosts: controller\n  gather_facts: false\n  tasks: []\n")
    (tmp_path / "inv.ini").write_text("[other]\nx ansible_connection=local\n")
    (tmp_path / "bad.yml").write_text("---\nplugin: no.such.plugin\n")
    exe = shutil.which("ansible-playbook")

    unlimited = subprocess.run([exe, "-i", "inv.ini", "pb.yml"], cwd=tmp_path, capture_output=True)
    limited = subprocess.run(
        [exe, "-i", "inv.ini", "pb.yml", "--limit", "controller"], cwd=tmp_path, capture_output=True
    )
    unparsed = subprocess.run(
        [exe, "-i", "bad.yml", "pb.yml", "--limit", "controller"],
        cwd=tmp_path,
        capture_output=True,
        env=climorc_env(),
    )
    assert unlimited.returncode == 0  # the silent no-op this guards against
    assert limited.returncode != 0
    assert unparsed.returncode != 0


# --- doctor -----------------------------------------------------------------------


def test_doctor_fails_on_missing_collections_and_offers_the_install(collections_dir):
    result = doctor._check_collections()
    assert result.status == "fail"
    assert "google.cloud" in result.detail
    assert result.install and "ansible-galaxy" in result.install[0]


def test_doctor_is_green_when_collections_are_installed(collections_dir):
    for name in galaxy.required():
        _install(collections_dir, name)
    assert doctor._check_collections().status == "ok"


def test_ansible_ssh_has_keepalives():
    """A silently dead connection must fail within minutes, not hang a configure."""
    import configparser

    from climorc.utils.paths import tool_root

    for cfg in ("gcp/ansible/ansible.cfg", "aws/ansible/ansible.cfg"):
        p = configparser.ConfigParser()
        p.read(tool_root() / cfg)
        args = p["ssh_connection"]["ssh_args"]
        assert "ServerAliveInterval=30" in args and "ServerAliveCountMax=6" in args, cfg
        # Overriding ssh_args drops Ansible's defaults unless they are restated.
        assert "ControlPersist" in args, cfg
