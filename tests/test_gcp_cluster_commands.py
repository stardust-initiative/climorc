"""Tests for climorc.gcp.cluster — GCP cluster lifecycle commands.

`run` is patched, so these assert the exact subprocess sequence (command, cwd,
env) each verb issues — the behavioral parity with the old Makefile targets —
without touching terraform/gcluster/ansible.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from climorc.app import app
from climorc.exceptions import ClimorcError

runner = CliRunner()


@pytest.fixture
def gcp_env(mocker):
    """Patch auth + the runner; return the run mock."""
    mocker.patch("climorc.gcp.cluster.check_gcp_authentication")
    return mocker.patch("climorc.gcp.cluster.run")


def _cmds(run_mock):
    return [c.args[0] for c in run_mock.call_args_list]


# --- configure ---


def test_configure_runs_ansible(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "configure", "alpha"])
    assert result.exit_code == 0, result.output
    cmds = _cmds(gcp_env)
    assert len(cmds) == 1
    assert Path(cmds[0][0]).name == "ansible-playbook" and cmds[0][1] == "-i"
    assert "playbooks/site.yml" in cmds[0]
    i = cmds[0].index("--limit")
    assert cmds[0][i + 1] == "controller"
    # The OS Login key, which plain ssh would never offer on its own.
    assert cmds[0][cmds[0].index("--private-key") + 1] == "/keys/google_compute_engine"
    call = gcp_env.call_args_list[0]
    assert str(call.kwargs["cwd"]).endswith("gcp/ansible")
    # Inventory points at the alpha-prod inventory.
    assert "inventories/alpha/gcp_compute.yml" in cmds[0][cmds[0].index("-i") + 1]


def test_configure_dev_alias_uses_dev_inventory(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "configure", "alpha-dev"])
    assert result.exit_code == 0, result.output
    cmd = _cmds(gcp_env)[0]
    assert "alpha-dev/gcp_compute.yml" in cmd[cmd.index("-i") + 1]


def test_configure_failure_exits_1(mocker):
    mocker.patch("climorc.gcp.cluster.check_gcp_authentication")
    mocker.patch("climorc.gcp.cluster.run", side_effect=ClimorcError("boom"))
    result = runner.invoke(app, ["gcp", "cluster", "configure", "alpha"])
    assert result.exit_code == 1
    assert "Configure failed" in result.output


# --- create ---


def test_create_runs_deploy_sh(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "create", "alpha-dev"])
    assert result.exit_code == 0, result.output
    cmds = _cmds(gcp_env)
    assert cmds == [["./deploy.sh", "create"]]
    call = gcp_env.call_args_list[0]
    assert str(call.kwargs["cwd"]).endswith("gcp/deployments/alpha-dev")
    assert call.kwargs["env"]["FORCE"] == "true"
    # No PROJECT_ID injected — deploy.sh + terraform both take it from tfvars.
    assert "PROJECT_ID" not in call.kwargs["env"]


# --- deploy ---


def test_deploy_full_sequence(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "deploy", "alpha"])
    assert result.exit_code == 0, result.output
    cmds = _cmds(gcp_env)
    assert len(cmds) == 5
    assert cmds[0][0] == "terraform" and cmds[0][2] == "init"
    assert cmds[1][0] == "terraform" and "apply" in cmds[1] and "-auto-approve" in cmds[1]
    assert cmds[2] == ["./deploy.sh", "create"]
    assert cmds[3] == ["./deploy.sh", "deploy"]
    assert Path(cmds[4][0]).name == "ansible-playbook"
    # terraform -chdir points at the prod deployment dir.
    assert cmds[0][1].startswith("-chdir=") and cmds[0][1].endswith("gcp/deployments/alpha")
    # deploy.sh runs in the deployment dir with FORCE (project comes from tfvars).
    create_call = gcp_env.call_args_list[2]
    assert str(create_call.kwargs["cwd"]).endswith("gcp/deployments/alpha")
    assert create_call.kwargs["env"]["FORCE"] == "true"
    assert "PROJECT_ID" not in create_call.kwargs["env"]
    # ansible configure runs from gcp/ansible.
    assert str(gcp_env.call_args_list[4].kwargs["cwd"]).endswith("gcp/ansible")


def test_deploy_default_alias_is_alpha(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "deploy"])
    assert result.exit_code == 0, result.output
    assert str(gcp_env.call_args_list[2].kwargs["cwd"]).endswith("gcp/deployments/alpha")


def test_deploy_us_alias(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "deploy", "beta"])
    assert result.exit_code == 0, result.output
    assert str(gcp_env.call_args_list[2].kwargs["cwd"]).endswith("gcp/deployments/beta")


def test_deploy_failure_exits_1(mocker):
    mocker.patch("climorc.gcp.cluster.check_gcp_authentication")
    mocker.patch("climorc.gcp.cluster.run", side_effect=ClimorcError("terraform blew up"))
    result = runner.invoke(app, ["gcp", "cluster", "deploy", "alpha"])
    assert result.exit_code == 1
    assert "Deploy failed" in result.output


# --- destroy (prod gate) ---


def test_destroy_prod_aborts_on_no(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "destroy", "alpha"], input="n\n")
    assert result.exit_code != 0
    gcp_env.assert_not_called()


def test_destroy_prod_proceeds_on_yes(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "destroy", "alpha"], input="y\n")
    assert result.exit_code == 0, result.output
    assert _cmds(gcp_env) == [["./deploy.sh", "destroy"]]
    call = gcp_env.call_args_list[0]
    assert str(call.kwargs["cwd"]).endswith("gcp/deployments/alpha")
    assert call.kwargs["env"]["FORCE"] == "true"
    # No PROJECT_ID injected — the destroy sweep must use the tfvars project.
    assert "PROJECT_ID" not in call.kwargs["env"]


def test_destroy_prod_yes_flag_skips_prompt(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "destroy", "alpha", "--yes"])
    assert result.exit_code == 0, result.output
    assert "Continue?" not in result.output
    assert _cmds(gcp_env) == [["./deploy.sh", "destroy"]]


def test_destroy_dev_has_no_gate(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "destroy", "alpha-dev"])
    assert result.exit_code == 0, result.output
    assert "Continue?" not in result.output
    assert _cmds(gcp_env) == [["./deploy.sh", "destroy"]]
    assert str(gcp_env.call_args_list[0].kwargs["cwd"]).endswith("gcp/deployments/alpha-dev")


# --- unknown alias ---


def test_unknown_alias_errors(gcp_env):
    result = runner.invoke(app, ["gcp", "cluster", "deploy", "nope"])
    assert result.exit_code != 0
    assert isinstance(result.exception, ClimorcError)
    gcp_env.assert_not_called()


# --- GCP project env (every child targets the cluster's project) ---

_PROJECT_VARS = ("CLIMORC_GCP_PROJECT", "CLOUDSDK_CORE_PROJECT", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_QUOTA_PROJECT")


def test_every_deploy_child_targets_the_cluster_project(gcp_env, mocker):
    """Not gcloud's active project, and not the global default either: a cluster that
    lives in another project must be reached through its own."""
    import climorc.gcp.cluster as gc

    real = gc._resolve
    mocker.patch.object(gc, "_resolve", side_effect=lambda a: (a, {**real(a)[1], "project": "cluster-proj"}))
    result = runner.invoke(app, ["gcp", "cluster", "deploy", "alpha-dev"])
    assert result.exit_code == 0, result.output
    assert len(gcp_env.call_args_list) == 5
    for call in gcp_env.call_args_list:
        env = call.kwargs["env"]
        assert {v: env[v] for v in _PROJECT_VARS} == dict.fromkeys(_PROJECT_VARS, "cluster-proj"), call.args[0]


def test_operator_shell_project_does_not_leak(gcp_env, monkeypatch):
    monkeypatch.setenv("CLOUDSDK_CORE_PROJECT", "some-other-project")
    result = runner.invoke(app, ["gcp", "cluster", "destroy", "alpha-dev"])
    assert result.exit_code == 0, result.output
    env = gcp_env.call_args_list[0].kwargs["env"]
    assert env["CLOUDSDK_CORE_PROJECT"] != "some-other-project"
    assert env["CLOUDSDK_CORE_PROJECT"] == env["CLIMORC_GCP_PROJECT"]
