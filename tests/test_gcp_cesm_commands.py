"""Tests for climorc.gcp.cesm CLI commands — ssh (cluster controller), status."""

from typer.testing import CliRunner

from climorc.app import app
from climorc.exceptions import ClimorcError
from tests.conftest import make_subprocess_result

runner = CliRunner()


# --- ssh (cluster controller) ---


def test_ssh_cluster_default(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.cesm.gcp_iap_ssh")

    result = runner.invoke(app, ["gcp", "cesm", "ssh"])
    assert result.exit_code == 0
    assert "Connecting" in result.output


def test_ssh_runs_a_command_instead_of_a_shell(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    ssh = mocker.patch("climorc.gcp.cesm.gcp_iap_ssh", return_value=0)

    result = runner.invoke(app, ["gcp", "cesm", "ssh", "squeue"])
    assert result.exit_code == 0
    assert ssh.call_args.args[3] == "squeue"


def test_ssh_command_words_are_joined(mocker):
    """`ssh -- squeue -u me` must reach the host as one command line."""
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    ssh = mocker.patch("climorc.gcp.cesm.gcp_iap_ssh", return_value=0)

    result = runner.invoke(app, ["gcp", "cesm", "ssh", "--", "sinfo", "-o", "%P"])
    assert result.exit_code == 0
    assert ssh.call_args.args[3] == "sinfo -o %P"


def test_ssh_single_quoted_command_passes_through(mocker):
    """`ssh 'a; b'` must reach the remote shell intact — joining must not re-quote."""
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    ssh = mocker.patch("climorc.gcp.cesm.gcp_iap_ssh", return_value=0)

    result = runner.invoke(app, ["gcp", "cesm", "ssh", "hostname; whoami"])
    assert result.exit_code == 0
    assert ssh.call_args.args[3] == "hostname; whoami"


def test_ssh_propagates_the_remote_exit_code(mocker):
    """The point of a non-interactive command is that scripts can test it."""
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.cesm.gcp_iap_ssh", return_value=3)

    assert runner.invoke(app, ["gcp", "cesm", "ssh", "false"]).exit_code == 3


def test_ssh_interactive_does_not_propagate_a_status(mocker):
    """An interactive session raises on connect failure; its exit status is not a
    remote command's result and must not become climorc's."""
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.cesm.gcp_iap_ssh", return_value=130)

    assert runner.invoke(app, ["gcp", "cesm", "ssh"]).exit_code == 0


def test_ssh_cluster_no_controller(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=None,
    )

    result = runner.invoke(app, ["gcp", "cesm", "ssh"])
    assert result.exit_code == 1
    assert "Controller not found" in result.output


def test_ssh_cluster_error(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch(
        "climorc.gcp.cesm.gcp_iap_ssh",
        side_effect=ClimorcError("IAP tunnel failed"),
    )

    result = runner.invoke(app, ["gcp", "cesm", "ssh"])
    assert result.exit_code == 1
    assert "Error connecting" in result.output


def test_ssh_cluster_with_cluster_flag(mocker):
    """--cluster eu should use the EU cluster name for controller lookup."""
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mock_find = mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.cesm.gcp_iap_ssh")

    result = runner.invoke(app, ["gcp", "cesm", "ssh", "--cluster", "euw4"])
    assert result.exit_code == 0
    mock_find.assert_called_once_with("cesm-euw4b", "test-project")


def test_ssh_cluster_with_usc1_cluster_flag(mocker):
    """--cluster usc1 should use the US cluster name for controller lookup."""
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mock_find = mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("cesmusc1b-controller", "us-central1-b"),
    )
    mocker.patch("climorc.gcp.cesm.gcp_iap_ssh")

    result = runner.invoke(app, ["gcp", "cesm", "ssh", "--cluster", "usc1"])
    assert result.exit_code == 0
    mock_find.assert_called_once_with("cesm-usc1b", "test-project")


# --- status (cluster-only) ---


def test_status_with_jobs(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_list_cluster_instances",
        return_value=(
            "NAME           ZONE             MACHINE_TYPE    STATUS\n"
            "controller-1   europe-west4-b   c3-standard-8   RUNNING\n"
        ),
    )
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch(
        "climorc.gcp.cesm.gcp_iap_ssh_command",
        return_value=make_subprocess_result(
            stdout="JOBID PARTITION NAME USER STATE TIME TIME_LIMIT NODES NODELIST\n"
            "42    h4d       test user1 RUNNING 00:30 UNLIMITED 1 node-0\n"
        ),
    )
    mocker.patch("climorc.gcp.cesm.gcp_list_lustre_instances", return_value="lustre-1  ACTIVE  8796  default\n")

    result = runner.invoke(app, ["gcp", "cesm", "status"])
    assert result.exit_code == 0
    assert "controller-1" in result.output
    assert "RUNNING" in result.output


def test_status_no_controller(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_list_cluster_instances",
        return_value="NAME  ZONE  MACHINE_TYPE  STATUS\n",
    )
    mocker.patch(
        "climorc.gcp.cesm.gcp_find_cluster_controller",
        return_value=None,
    )
    mocker.patch("climorc.gcp.cesm.gcp_list_lustre_instances", return_value="")

    result = runner.invoke(app, ["gcp", "cesm", "status"])
    assert result.exit_code == 0
    assert "Controller not found" in result.output


def test_status_no_instances(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.cesm.gcp_list_cluster_instances", return_value="")
    mocker.patch("climorc.gcp.cesm.gcp_find_cluster_controller", return_value=None)
    mocker.patch("climorc.gcp.cesm.gcp_list_lustre_instances", return_value="")

    result = runner.invoke(app, ["gcp", "cesm", "status"])
    assert result.exit_code == 0
    assert "No cluster instances found" in result.output


def test_status_error(mocker):
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.cesm.gcp_list_cluster_instances",
        side_effect=ClimorcError("API error"),
    )

    result = runner.invoke(app, ["gcp", "cesm", "status"])
    assert result.exit_code == 1
    assert "Error getting cluster status" in result.output


def test_status_with_cluster_flag(mocker):
    """--cluster eu should use the EU cluster name."""
    mocker.patch("climorc.gcp.cesm.check_gcp_authentication")
    mocker.patch("climorc.gcp.cesm.get_gcp_project_id", return_value="test-project")
    mock_list = mocker.patch("climorc.gcp.cesm.gcp_list_cluster_instances", return_value="")
    mocker.patch("climorc.gcp.cesm.gcp_find_cluster_controller", return_value=None)
    mocker.patch("climorc.gcp.cesm.gcp_list_lustre_instances", return_value="")

    result = runner.invoke(app, ["gcp", "cesm", "status", "--cluster", "euw4"])
    assert result.exit_code == 0
    mock_list.assert_called_once_with("cesm-euw4b", "test-project")
