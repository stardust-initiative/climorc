"""GCP Ansible settings coexist with per-cluster private-mods configuration."""

import json
from pathlib import Path

import pytest

from climorc import registry, workspace
from climorc.exceptions import ClimorcError


def config(zone="us-central1-a", **extra):
    return registry.normalize_gcp("demo-dev", {"zone": zone, **extra}, prefix="demo", project="test-project")


def test_configure_carries_ssh_and_role_choices(mocker):
    from climorc.gcp.cluster import _run_configure

    values = {
        "ansible_user": "operator_oslogin",
        "ansible_ssh_private_key_file": "/home/operator/.ssh/cluster",
        "ansible_ssh_common_args": (
            '-o ProxyCommand="/opt/sdk/bin/gcloud compute start-iap-tunnel %h 22 --listen-on-stdin"'
        ),
        "climorc_enable_observability": False,
        "climorc_install_cesm22": False,
    }
    cfg = config(ansible_vars=values)
    mocker.patch("climorc.gcp.cluster.ansible_inventory", return_value=Path("/tmp/inventory"))
    run = mocker.patch("climorc.gcp.cluster.run")
    _run_configure(cfg)
    cmd = run.call_args.args[0]
    assert json.loads(cmd[cmd.index("--extra-vars") + 1]) == values
    inventory = workspace._gcp_inventory(cfg)
    assert inventory["zones"] == ["us-central1-a"]
    assert inventory["compose"]["ansible_user"] == repr("operator_oslogin")


def test_proxy_zone_follows_configuration():
    import ast

    for zone in ("us-central1-a", "us-central1-b"):
        cfg = config(zone, ansible_vars={"climorc_gcloud_executable": "/opt/sdk/bin/gcloud"})
        proxy = ast.literal_eval(workspace._gcp_inventory(cfg)["compose"]["ansible_ssh_common_args"])
        assert f"--zone={zone}" in proxy
        assert "/opt/sdk/bin/gcloud" in proxy


@pytest.mark.parametrize("bad", ["invalid", [], False])
def test_ansible_settings_require_mapping(bad):
    with pytest.raises(ClimorcError, match="ansible_vars must be a mapping"):
        config(ansible_vars=bad)


def test_configure_keeps_mods_environment(mocker):
    from climorc.gcp.cluster import _run_configure

    cfg = config(ansible_vars={"ansible_user": "oslogin"}, cesm_mods={"repo": "git@github.com:example/mods.git"})
    mocker.patch("climorc.gcp.cluster.ansible_inventory", return_value=Path("/tmp/inventory"))
    run = mocker.patch("climorc.gcp.cluster.run")
    _run_configure(cfg)
    assert "git@github.com:example/mods.git" in run.call_args.kwargs["env"].values()
    assert "--extra-vars" in run.call_args.args[0]
