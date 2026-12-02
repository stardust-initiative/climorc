"""Regressions for the supported isolated readiness path (no cloud calls)."""

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from climorc import registry, workspace
from climorc.app import app
from climorc.exceptions import ClimorcError


def config(zone="us-central1-a", **extra):
    return registry.normalize_gcp(
        "demo-dev",
        dict(
            zone=zone,
            region="us-central1",
            shape="h4d",
            cluster_name="demo-cluster",
            slurm_label="democluster",
            dedicated_identity=True,
            network="demo-vpc",
            bucket="demo-data",
            backend_prefix="demo/base",
            gcluster_backend_prefix="demo/cluster",
            image="demo-image-immutable-name",
            nodes={"h4d": 2},
            **extra,
        ),
        prefix="demo",
        project="test-project",
    )


@pytest.mark.parametrize("zone", ["us-central1-a", "us-central1-b"])
def test_zone_change_preserves_identity_state_and_image(zone):
    cfg = config(zone)
    bp = workspace.render_blueprint(cfg)
    assert bp["vars"]["zone"] == zone
    assert bp["vars"]["gcluster_backend_prefix"] == "demo/cluster"
    assert cfg["backend_prefix"] == "demo/base"
    modules = [m for g in bp["deployment_groups"] for m in g["modules"]]
    for m in modules:
        if "machine_type" in m.get("settings", {}):
            assert m["settings"]["service_account_email"] == "demo-cluster@test-project.iam.gserviceaccount.com"
            assert m["settings"]["instance_image"] == {"name": "demo-image-immutable-name", "project": "test-project"}
        if m["source"].endswith("/startup-script"):
            assert m["settings"]["bucket_viewers"] == [
                "serviceAccount:demo-cluster@test-project.iam.gserviceaccount.com"
            ]
    controller = next(m for m in modules if m["id"] == "slurm_controller")
    assert controller["settings"]["slurm_cluster_name"] == "democluster"
    nodes = next(m for m in modules if m["id"] == "h4d_nodeset")
    assert nodes["settings"]["node_count_static"] == 0
    assert bp["vars"]["h4d_max_nodes"] == 2


def test_identity_uses_tfvars_account_override():
    bp = workspace.render_blueprint(config(tfvars={"service_account_name": "other-demo-sa"}))
    ctl = next(m for g in bp["deployment_groups"] for m in g["modules"] if m["id"] == "slurm_controller")
    assert ctl["settings"]["service_account_email"].startswith("other-demo-sa@")


def test_opt_in_validation():
    with pytest.raises(ClimorcError, match="boolean"):
        registry.normalize_gcp("x", {"zone": "us-central1-a", "dedicated_identity": "false"}, prefix="p", project="p")
    with pytest.raises(ClimorcError, match="requires dedicated_identity"):
        registry.normalize_gcp(
            "x", {"zone": "us-central1-a", "tfvars": {"isolated_readiness": True}}, prefix="p", project="p"
        )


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


def test_image_cli_explicit_builder(mocker):
    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="test-project")
    run = mocker.patch("climorc.gcp.images.run")
    result = CliRunner().invoke(
        app,
        [
            "gcp",
            "image",
            "build",
            "--service-account",
            "demo@test-project.iam.gserviceaccount.com",
            "--network",
            "demo-vpc",
            "--subnetwork",
            "demo-controller-subnet",
            "--image-name-prefix",
            "demo-image",
            "--no-observability",
        ],
    )
    assert result.exit_code == 0, result.output
    cmd = run.call_args.args[0]
    for arg in [
        "builder_service_account_email=demo@test-project.iam.gserviceaccount.com",
        "network=demo-vpc",
        "subnetwork=demo-controller-subnet",
        "image_name_prefix=demo-image",
        "enable_observability=false",
    ]:
        assert arg in cmd


def test_base_defaults_to_read_only_plan(mocker):
    mocker.patch("climorc.gcp.cluster.check_gcp_authentication")
    mocker.patch("climorc.gcp.cluster._resolve", return_value=("demo-dev", config()))
    mocker.patch("climorc.gcp.cluster.deployment_dir", return_value=Path("/tmp/base"))
    run = mocker.patch("climorc.gcp.cluster.run")
    result = CliRunner().invoke(app, ["gcp", "cluster", "base", "demo-dev"])
    assert result.exit_code == 0, result.output
    assert run.call_args.args[0] == ["terraform", "-chdir=/tmp/base", "plan", "-input=false"]
    result = CliRunner().invoke(app, ["gcp", "cluster", "base", "demo-dev", "--apply"])
    assert result.exit_code == 0, result.output
    assert run.call_args.args[0] == ["terraform", "-chdir=/tmp/base", "apply"]


def test_required_roles_not_disabled_with_integrations():
    play = yaml.safe_load(Path("gcp/ansible/playbooks/site.yml").read_text())[0]
    assert "cesm-common" in play["roles"]
    assert "cesm-cime-config" in play["roles"]
    helper = next(role for role in play["roles"] if isinstance(role, dict) and role["role"] == "cesm-helpers")
    assert "when" not in helper
    for role in play["roles"]:
        if isinstance(role, dict) and role["role"] in [
            "gcp-secrets",
            "observability-base",
            "observability-config",
            "cesm-install",
        ]:
            assert "when" in role


def test_proxy_zone_follows_configuration():
    import ast

    for zone in ("us-central1-a", "us-central1-b"):
        cfg = config(zone, ansible_vars={"climorc_gcloud_executable": "/opt/sdk/bin/gcloud"})
        proxy = ast.literal_eval(workspace._gcp_inventory(cfg)["compose"]["ansible_ssh_common_args"])
        assert f"--zone={zone}" in proxy
        assert "/opt/sdk/bin/gcloud" in proxy
