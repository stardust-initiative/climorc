"""Tests for climorc.aws.cesm CLI commands — ssh and status."""

from typer.testing import CliRunner

from climorc.app import app
from climorc.exceptions import ClimorcError
from tests.conftest import make_subprocess_result

runner = CliRunner()


# --- ssh (SSM default) ---


def test_ssh_ssm_default(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    mocker.patch("climorc.aws.cesm.ssm_start_session")

    result = runner.invoke(app, ["aws", "cesm", "ssh"])
    assert result.exit_code == 0
    assert "Connecting" in result.output


def test_ssh_runs_a_command_over_the_keyless_ssm_transport(mocker):
    """A command must not silently switch to the ssh-over-SSM path, which needs an
    SSH key on the head node the keyless default deliberately avoids."""
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    remote = mocker.patch(
        "climorc.aws.cesm.ssm_ssh_remote_command",
        return_value=make_subprocess_result(returncode=0),
    )
    session = mocker.patch("climorc.aws.cesm.ssm_start_session")

    result = runner.invoke(app, ["aws", "cesm", "ssh", "squeue", "--profile", "test-profile"])
    assert result.exit_code == 0
    session.assert_not_called()
    assert remote.call_args.args[2] == "squeue"
    assert remote.call_args.kwargs["capture"] is False


def test_ssh_command_words_are_joined(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    remote = mocker.patch(
        "climorc.aws.cesm.ssm_ssh_remote_command",
        return_value=make_subprocess_result(returncode=0),
    )

    result = runner.invoke(app, ["aws", "cesm", "ssh", "--profile", "test-profile", "--", "sinfo", "-o", "%P"])
    assert result.exit_code == 0
    assert remote.call_args.args[2] == "sinfo -o %P"


def test_ssh_propagates_the_remote_exit_code(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    mocker.patch(
        "climorc.aws.cesm.ssm_ssh_remote_command",
        return_value=make_subprocess_result(returncode=3),
    )

    result = runner.invoke(app, ["aws", "cesm", "ssh", "false", "--profile", "test-profile"])
    assert result.exit_code == 3


def test_ssh_interactive_does_not_propagate_a_status(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    session = mocker.patch("climorc.aws.cesm.ssm_start_session")

    result = runner.invoke(app, ["aws", "cesm", "ssh", "--profile", "test-profile"])
    assert result.exit_code == 0
    session.assert_called_once()


def test_ssh_accepts_a_full_cluster_name(mocker):
    """--cluster and the registry `default` both take an alias or a cluster_name."""
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mock_get_id = mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    mocker.patch("climorc.aws.cesm.ssm_start_session")

    result = runner.invoke(app, ["aws", "cesm", "ssh", "--cluster", "cesm-xxn1b-prod", "--profile", "test-profile"])
    assert result.exit_code == 0
    mock_get_id.assert_called_once_with("cesm-xxn1b-prod", "xx-north-1", "test-profile")


def test_ssh_ssm_plugin_missing(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=False)

    result = runner.invoke(app, ["aws", "cesm", "ssh"])
    assert result.exit_code == 1
    assert "SSM Session Manager plugin" in result.output


def test_ssh_instance_not_found(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value=None,
    )

    result = runner.invoke(app, ["aws", "cesm", "ssh"])
    assert result.exit_code == 1
    assert "Could not get head node" in result.output


def test_ssh_connection_error(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    mocker.patch(
        "climorc.aws.cesm.ssm_start_session",
        side_effect=ClimorcError("connection refused"),
    )

    result = runner.invoke(app, ["aws", "cesm", "ssh"])
    assert result.exit_code == 1
    assert "Error connecting" in result.output


def test_ssh_auth_failure(mocker):
    mocker.patch(
        "climorc.aws.cesm.check_aws_authentication",
        side_effect=SystemExit(1),
    )

    result = runner.invoke(app, ["aws", "cesm", "ssh"])
    assert result.exit_code != 0


# --- status ---


def test_status_success(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch(
        "climorc.aws.cesm.describe_pcluster",
        return_value={
            "clusterStatus": "CREATE_COMPLETE",
            "headNode": {
                "publicIpAddress": "1.2.3.4",
                "instanceId": "i-abc123",
                "state": "running",
            },
            "region": "xx-north-1",
            "version": "3.9.0",
        },
    )
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.ssm_ssh_remote_command",
        return_value=make_subprocess_result(
            stdout="JOBID PARTITION NAME USER STATE TIME TIME_LIMIT NODES NODELIST\n"
            "123   compute   test.run user1 RUNNING 01:00 UNLIMITED 1 node-1\n"
        ),
    )

    result = runner.invoke(app, ["aws", "cesm", "status"])
    assert result.exit_code == 0
    assert "CREATE_COMPLETE" in result.output
    assert "1.2.3.4" in result.output


def test_status_no_jobs(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch(
        "climorc.aws.cesm.describe_pcluster",
        return_value={
            "clusterStatus": "CREATE_COMPLETE",
            "headNode": {
                "publicIpAddress": "1.2.3.4",
                "instanceId": "i-abc123",
                "state": "running",
            },
            "region": "xx-north-1",
            "version": "3.9.0",
        },
    )
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.ssm_ssh_remote_command",
        return_value=make_subprocess_result(stdout="No jobs running\n"),
    )

    result = runner.invoke(app, ["aws", "cesm", "status"])
    assert result.exit_code == 0
    assert "No jobs currently running" in result.output


def test_status_cluster_not_found(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch(
        "climorc.aws.cesm.describe_pcluster",
        side_effect=ClimorcError("Cluster 'cesm-cluster' does not exist"),
    )

    result = runner.invoke(app, ["aws", "cesm", "status"])
    assert result.exit_code == 1
    assert "does not exist" in result.output


# --- --cluster flag ---


def test_ssh_with_cluster_flag(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mock_get_id = mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    mocker.patch("climorc.aws.cesm.ssm_start_session")

    # Explicit --profile keeps the assertion independent of the (org-specific,
    # empty-by-default) AWS_DEFAULT_PROFILE; this test is about cluster resolution.
    result = runner.invoke(app, ["aws", "cesm", "ssh", "--cluster", "delta", "--profile", "test-profile"])
    assert result.exit_code == 0
    # Verify it resolved "delta" to "cesm-xxn1b-prod" region "xx-north-1"
    mock_get_id.assert_called_once_with("cesm-xxn1b-prod", "xx-north-1", "test-profile")


def test_status_with_cluster_flag(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch(
        "climorc.aws.cesm.describe_pcluster",
        return_value={
            "clusterStatus": "CREATE_COMPLETE",
            "headNode": {
                "publicIpAddress": "1.2.3.4",
                "instanceId": "i-abc123",
                "state": "running",
            },
            "region": "xx-north-1",
            "version": "3.9.0",
        },
    )
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mocker.patch(
        "climorc.aws.cesm.ssm_ssh_remote_command",
        return_value=make_subprocess_result(stdout="No jobs running\n"),
    )

    result = runner.invoke(app, ["aws", "cesm", "status", "--cluster", "delta"])
    assert result.exit_code == 0
    assert "cesm-xxn1b-prod" in result.output


def test_ssh_cluster_name_overrides_cluster_flag(mocker):
    mocker.patch("climorc.aws.cesm.check_aws_authentication")
    mocker.patch("climorc.aws.cesm.check_ssm_plugin_installed", return_value=True)
    mock_get_id = mocker.patch(
        "climorc.aws.cesm.get_parallelcluster_head_node_instance_id",
        return_value="i-abc123",
    )
    mocker.patch("climorc.aws.cesm.ssm_start_session")

    result = runner.invoke(
        app,
        ["aws", "cesm", "ssh", "--cluster", "delta", "--cluster-name", "custom-cluster", "--profile", "test-profile"],
    )
    assert result.exit_code == 0
    mock_get_id.assert_called_once_with("custom-cluster", "xx-north-1", "test-profile")
