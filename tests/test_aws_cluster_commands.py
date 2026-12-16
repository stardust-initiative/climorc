"""Tests for climorc.aws.cluster — AWS cluster lifecycle commands.

`run` is patched, so these assert the exact subprocess sequence (command, cwd)
each verb issues — the behavioral parity with the old Makefile targets —
without touching terraform/ansible. Key AWS specifics covered: prod deploy does
NOT auto-approve, dev reattaches its data bucket, and prod has no destroy path.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from climorc.app import app
from climorc.exceptions import ClimorcError

runner = CliRunner()


@pytest.fixture
def aws_env(mocker):
    """Patch auth + the runner; return the run mock."""
    mocker.patch("climorc.aws.cluster.check_aws_authentication")
    return mocker.patch("climorc.aws.cluster.run")


def _cmds(run_mock):
    return [c.args[0] for c in run_mock.call_args_list]


# --- configure ---


def test_configure_runs_ansible(aws_env):
    result = runner.invoke(app, ["aws", "cluster", "configure", "delta"])
    assert result.exit_code == 0, result.output
    cmds = _cmds(aws_env)
    assert len(cmds) == 1
    assert Path(cmds[0][0]).name == "ansible-playbook" and cmds[0][1] == "-i"
    assert "inventories/delta/aws_ec2.yml" in cmds[0][cmds[0].index("-i") + 1]
    assert str(aws_env.call_args_list[0].kwargs["cwd"]).endswith("aws/ansible")


def test_configure_failure_exits_1(mocker):
    mocker.patch("climorc.aws.cluster.check_aws_authentication")
    mocker.patch("climorc.aws.cluster.run", side_effect=ClimorcError("boom"))
    result = runner.invoke(app, ["aws", "cluster", "configure", "delta"])
    assert result.exit_code == 1
    assert "Configure failed" in result.output


# --- deploy: prod reviews the plan (no -auto-approve) ---


def test_deploy_prod_sequence_no_auto_approve(aws_env):
    result = runner.invoke(app, ["aws", "cluster", "deploy", "delta"])
    assert result.exit_code == 0, result.output
    cmds = _cmds(aws_env)
    assert len(cmds) == 3
    assert cmds[0][0] == "terraform" and cmds[0][2] == "init"
    assert cmds[1][0] == "terraform" and "apply" in cmds[1]
    assert "-auto-approve" not in cmds[1]  # prod: review the plan
    assert Path(cmds[2][0]).name == "ansible-playbook"
    assert cmds[0][1].endswith("aws/deployments/delta")


def test_deploy_default_alias_is_delta(aws_env):
    result = runner.invoke(app, ["aws", "cluster", "deploy"])
    assert result.exit_code == 0, result.output
    assert _cmds(aws_env)[0][1].endswith("aws/deployments/delta")


# --- deploy: dev reattaches the data bucket, then auto-approves ---


def test_deploy_dev_reattaches_and_auto_approves(aws_env):
    result = runner.invoke(app, ["aws", "cluster", "deploy", "delta-dev"])
    assert result.exit_code == 0, result.output
    cmds = _cmds(aws_env)
    assert len(cmds) == 4
    assert cmds[0][2] == "init"
    assert cmds[1][0].endswith("dev_persistent_storage.sh") and cmds[1][1] == "reattach"
    assert cmds[1][2].endswith("aws/deployments/delta-dev")
    assert cmds[2][0] == "terraform" and "apply" in cmds[2] and "-auto-approve" in cmds[2]
    assert Path(cmds[3][0]).name == "ansible-playbook"
    # the storage script runs from the repo root.
    from climorc.utils.paths import tool_root

    assert aws_env.call_args_list[1].kwargs["cwd"] == tool_root()


def test_deploy_failure_exits_1(mocker):
    mocker.patch("climorc.aws.cluster.check_aws_authentication")
    mocker.patch("climorc.aws.cluster.run", side_effect=ClimorcError("fsx timeout"))
    result = runner.invoke(app, ["aws", "cluster", "deploy", "delta"])
    assert result.exit_code == 1
    assert "Deploy failed" in result.output


# --- destroy: prod refused, dev detaches + destroys ---


def test_destroy_prod_is_refused(aws_env):
    result = runner.invoke(app, ["aws", "cluster", "destroy", "delta"])
    assert result.exit_code == 1
    assert "no destroy path" in result.output
    aws_env.assert_not_called()


def test_destroy_dev_detaches_then_destroys(aws_env):
    result = runner.invoke(app, ["aws", "cluster", "destroy", "delta-dev"])
    assert result.exit_code == 0, result.output
    cmds = _cmds(aws_env)
    assert len(cmds) == 3
    assert cmds[0][2] == "init"
    assert cmds[1][0].endswith("dev_persistent_storage.sh") and cmds[1][1] == "detach"
    assert cmds[2][0] == "terraform" and "destroy" in cmds[2] and "-auto-approve" in cmds[2]


def test_destroy_failure_exits_1(mocker):
    mocker.patch("climorc.aws.cluster.check_aws_authentication")
    mocker.patch("climorc.aws.cluster.run", side_effect=ClimorcError("state locked"))
    result = runner.invoke(app, ["aws", "cluster", "destroy", "delta-dev"])
    assert result.exit_code == 1
    assert "Destroy failed" in result.output


# --- unknown alias ---


def test_unknown_alias_errors(aws_env):
    result = runner.invoke(app, ["aws", "cluster", "deploy", "nope"])
    assert result.exit_code != 0
    assert isinstance(result.exception, ClimorcError)
    aws_env.assert_not_called()


@pytest.mark.parametrize("command", ["configure", "deploy", "destroy"])
def test_lifecycle_checks_the_configured_profile(mocker, command):
    """The auth check uses the same profile Terraform and Ansible do: with the default
    chain it drops AWS_PROFILE and fails on a machine that has only that profile."""
    from climorc.config import settings

    mocker.patch.object(settings.aws, "default_profile", "my-sso")
    auth = mocker.patch("climorc.aws.cluster.check_aws_authentication")
    mocker.patch("climorc.aws.cluster.run")
    runner.invoke(app, ["aws", "cluster", command, "delta-dev"])
    auth.assert_called_once_with("my-sso")
