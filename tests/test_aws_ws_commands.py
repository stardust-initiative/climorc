"""Tests for climorc.aws.ws CLI commands — all workstation commands."""

import base64
import subprocess
from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

from climorc.app import app
from climorc.exceptions import ClimorcError

runner = CliRunner()


def _decode_remote_script(command: str) -> str:
    """Extract and decode the base64 script from `echo <b64> | base64 -d | sudo bash`."""
    b64 = command.split()[1]
    return base64.b64decode(b64).decode()


# --- launch ---


def test_launch_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch(
        "climorc.aws.ws.get_aws_workstation_state",
        return_value=(None, None),
    )
    mocker.patch(
        "climorc.aws.ws.get_aws_vpc_and_subnet_from_cluster",
        return_value=("vpc-123", "subnet-456", "sg-789"),
    )
    mocker.patch("climorc.aws.ws.get_aws_private_subnet_with_nat", return_value="subnet-priv")
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.find_latest_ubuntu_ami", return_value="ami-ubuntu123")
    create = mocker.patch("climorc.aws.ws.create_workstation_ec2_instance", return_value="i-new123")
    mocker.patch("climorc.aws.ws.wait_for_ec2_instance_running")

    result = runner.invoke(app, ["aws", "ws", "launch", "test-ws"])
    assert result.exit_code == 0
    assert "created" in result.output.lower() or "running" in result.output.lower()
    # WS is created in the private (NAT-routed) subnet, not the head node's public one.
    assert create.call_args.args[3] == "subnet-priv"


def test_launch_no_private_subnet_errors(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_workstation_state", return_value=(None, None))
    mocker.patch(
        "climorc.aws.ws.get_aws_vpc_and_subnet_from_cluster",
        return_value=("vpc-123", "subnet-456", "sg-789"),
    )
    mocker.patch("climorc.aws.ws.get_aws_private_subnet_with_nat", return_value=None)

    result = runner.invoke(app, ["aws", "ws", "launch", "test-ws"])
    assert result.exit_code == 1
    assert "private" in result.output.lower() and "nat" in result.output.lower()


def test_launch_no_ami(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_workstation_state", return_value=(None, None))
    mocker.patch(
        "climorc.aws.ws.get_aws_vpc_and_subnet_from_cluster",
        return_value=("vpc-123", "subnet-456", "sg-789"),
    )
    mocker.patch("climorc.aws.ws.get_aws_private_subnet_with_nat", return_value="subnet-priv")
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.find_latest_ubuntu_ami", return_value=None)

    result = runner.invoke(app, ["aws", "ws", "launch", "test-ws"])
    assert result.exit_code == 1
    assert "Could not find Ubuntu" in result.output


def test_launch_create_error(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_workstation_state", return_value=(None, None))
    mocker.patch(
        "climorc.aws.ws.get_aws_vpc_and_subnet_from_cluster",
        return_value=("vpc-123", "subnet-456", "sg-789"),
    )
    mocker.patch("climorc.aws.ws.get_aws_private_subnet_with_nat", return_value="subnet-priv")
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.find_latest_ubuntu_ami", return_value="ami-ubuntu123")
    mocker.patch(
        "climorc.aws.ws.create_workstation_ec2_instance",
        side_effect=ClimorcError("insufficient capacity"),
    )

    result = runner.invoke(app, ["aws", "ws", "launch", "test-ws"])
    assert result.exit_code == 1
    assert "Error creating instance" in result.output


def test_launch_already_running(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch(
        "climorc.aws.ws.get_aws_workstation_state",
        return_value=("running", "i-existing"),
    )

    result = runner.invoke(app, ["aws", "ws", "launch", "test-ws"])
    assert result.exit_code == 0
    assert "already running" in result.output


# --- list ---


def test_list_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch(
        "climorc.aws.ws.list_workstation_instances",
        return_value="test-ws  i-123  running  10.0.0.1  t3.large\n",
    )

    result = runner.invoke(app, ["aws", "ws", "list"])
    assert result.exit_code == 0
    assert "test-ws" in result.output


def test_list_empty(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.list_workstation_instances", return_value="")

    result = runner.invoke(app, ["aws", "ws", "list"])
    assert result.exit_code == 0
    assert "No workstations found" in result.output


# --- start ---


def test_start_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.start_ec2_instance")
    mocker.patch("climorc.aws.ws.wait_for_ec2_instance_running")

    result = runner.invoke(app, ["aws", "ws", "start", "test-ws"])
    assert result.exit_code == 0
    assert "started" in result.output.lower()


def test_start_not_found(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value=None)

    result = runner.invoke(app, ["aws", "ws", "start", "ghost-ws"])
    assert result.exit_code == 1
    assert "not found" in result.output


# --- stop ---


def test_stop_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.stop_ec2_instance")

    result = runner.invoke(app, ["aws", "ws", "stop", "test-ws"])
    assert result.exit_code == 0
    assert "stopping" in result.output.lower()


def test_stop_not_found(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value=None)

    result = runner.invoke(app, ["aws", "ws", "stop", "ghost-ws"])
    assert result.exit_code == 1
    assert "not found" in result.output


# --- destroy ---


def test_destroy_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.terminate_ec2_instance")

    # Provide the machine name as confirmation input
    result = runner.invoke(app, ["aws", "ws", "destroy", "test-ws"], input="test-ws\n")
    assert result.exit_code == 0
    assert "terminated" in result.output.lower() or "being terminated" in result.output


def test_destroy_cancelled(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")

    result = runner.invoke(app, ["aws", "ws", "destroy", "test-ws"], input="wrong-name\n")
    assert result.exit_code == 1
    assert "does not match" in result.output


# --- ssh ---


def test_ssh_workstation(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.ssm_start_session")

    result = runner.invoke(app, ["aws", "ws", "ssh", "test-ws"])
    assert result.exit_code == 0
    assert "Connecting" in result.output


def test_ssh_runs_a_remote_command(mocker):
    """A workstation must be scriptable, as `cesm ssh <cmd>` already is."""
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-123")
    session = mocker.patch("climorc.aws.ws.ssm_start_session")
    remote = mocker.patch(
        "climorc.aws.ws.ssm_ssh_remote_command",
        return_value=subprocess.CompletedProcess(args=[], returncode=0),
    )

    result = runner.invoke(app, ["aws", "ws", "ssh", "my-ws", "--", "df", "-h"])
    assert result.exit_code == 0, result.output
    session.assert_not_called()
    assert remote.call_args.args[2] == "df -h"
    assert remote.call_args.kwargs["capture"] is False


def test_ssh_remote_command_propagates_exit_code(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-123")
    mocker.patch(
        "climorc.aws.ws.ssm_ssh_remote_command",
        return_value=subprocess.CompletedProcess(args=[], returncode=7),
    )

    result = runner.invoke(app, ["aws", "ws", "ssh", "my-ws", "false"])
    assert result.exit_code == 7


def test_destroy_yes_skips_the_prompt(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={})
    terminate = mocker.patch("climorc.aws.ws.terminate_ec2_instance")

    result = runner.invoke(app, ["aws", "ws", "destroy", "my-ws", "--yes"])
    assert result.exit_code == 0, result.output
    assert "type the machine name" not in result.output
    terminate.assert_called_once()


def test_ssh_headnode(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_parallelcluster_head_node_instance_id", return_value="i-head")
    mocker.patch("climorc.aws.ws.ssm_start_session")

    result = runner.invoke(app, ["aws", "ws", "ssh", "--headnode"])
    assert result.exit_code == 0
    assert "head node" in result.output.lower() or "Connecting" in result.output


def test_ssh_not_found(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value=None)

    result = runner.invoke(app, ["aws", "ws", "ssh", "ghost-ws"])
    assert result.exit_code == 1
    assert "not found" in result.output


# --- code ---


def test_code_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.ensure_ssm_ssh_config")
    mocker.patch("climorc.aws.ws.open_vscode_remote")

    result = runner.invoke(app, ["aws", "ws", "code", "test-ws"])
    assert result.exit_code == 0
    assert "VS Code" in result.output or "Launching" in result.output


def test_code_no_instance(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value=None)

    result = runner.invoke(app, ["aws", "ws", "code", "ghost-ws"])
    assert result.exit_code == 1
    assert "not found" in result.output


# --- download ---


def test_download_success(mocker):
    """Default download uses S3 staging (no --key)."""
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.uuid.uuid4", return_value=type("", (), {"hex": "abcdef123456"})())
    mocker.patch("climorc.aws.ws.ssm_send_shell_command", return_value="cmd-123")
    mocker.patch("climorc.aws.ws.ssm_wait_for_command", return_value="Success")
    mocker.patch("climorc.aws.ws.s3_cp")
    mocker.patch("climorc.aws.ws.s3_rm")

    result = runner.invoke(app, ["aws", "ws", "download", "/remote/file.nc"])
    assert result.exit_code == 0
    assert "Downloaded successfully" in result.output


def test_download_with_key(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mock_download = mocker.patch("climorc.aws.ws.ssm_scp_download")

    result = runner.invoke(app, ["aws", "ws", "download", "/remote/file.nc", "--key", "/path/to/key.pem"])
    assert result.exit_code == 0
    assert "Downloaded successfully" in result.output
    mock_download.assert_called_once()
    assert mock_download.call_args.kwargs["key_path"] == "/path/to/key.pem"


def test_download_error(mocker):
    """S3-based download error is handled gracefully."""
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.uuid.uuid4", return_value=type("", (), {"hex": "abcdef123456"})())
    mocker.patch("climorc.aws.ws.ssm_send_shell_command", return_value="cmd-123")
    mocker.patch(
        "climorc.aws.ws.ssm_wait_for_command",
        side_effect=ClimorcError("SSM command cmd-123 ended with status: Failed"),
    )
    mocker.patch("climorc.aws.ws.s3_rm")

    result = runner.invoke(app, ["aws", "ws", "download", "/remote/file.nc"])
    assert result.exit_code == 1
    assert "Error downloading" in result.output


# --- upload ---


def test_upload_success(mocker, tmp_path):
    """Default upload uses S3 staging (no --key)."""
    local_file = tmp_path / "data.nc"
    local_file.write_text("data")

    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.uuid.uuid4", return_value=type("", (), {"hex": "abcdef123456"})())
    mock_s3_cp = mocker.patch("climorc.aws.ws.s3_cp")
    mocker.patch("climorc.aws.ws.ssm_send_shell_command", return_value="cmd-123")
    mocker.patch("climorc.aws.ws.ssm_wait_for_command", return_value="Success")
    mocker.patch("climorc.aws.ws.s3_rm")

    result = runner.invoke(app, ["aws", "ws", "upload", str(local_file)])
    assert result.exit_code == 0
    assert "Uploaded successfully" in result.output
    mock_s3_cp.assert_called_once()


def test_upload_with_key(mocker, tmp_path):
    local_file = tmp_path / "data.nc"
    local_file.write_text("data")

    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mock_mkdir = mocker.patch("climorc.aws.ws.ssm_ssh_mkdir")
    mock_upload = mocker.patch("climorc.aws.ws.ssm_scp_upload")

    result = runner.invoke(app, ["aws", "ws", "upload", str(local_file), "--key", "/path/to/key.pem"])
    assert result.exit_code == 0
    assert "Uploaded successfully" in result.output
    mock_mkdir.assert_called_once()
    assert mock_mkdir.call_args.kwargs["key_path"] == "/path/to/key.pem"
    mock_upload.assert_called_once()
    assert mock_upload.call_args.kwargs["key_path"] == "/path/to/key.pem"


def test_upload_file_not_found(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")

    result = runner.invoke(app, ["aws", "ws", "upload", "/nonexistent/file.nc"])
    assert result.exit_code == 1
    assert "does not exist" in result.output


def test_upload_s3_cleanup_on_failure(mocker, tmp_path):
    """S3 staging is cleaned up even when SSM command fails."""
    local_file = tmp_path / "data.nc"
    local_file.write_text("data")

    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.uuid.uuid4", return_value=type("", (), {"hex": "abcdef123456"})())
    mocker.patch("climorc.aws.ws.s3_cp")
    mocker.patch("climorc.aws.ws.ssm_send_shell_command", return_value="cmd-123")
    mocker.patch(
        "climorc.aws.ws.ssm_wait_for_command",
        side_effect=ClimorcError("SSM command cmd-123 ended with status: Failed"),
    )
    mock_s3_rm = mocker.patch("climorc.aws.ws.s3_rm")

    result = runner.invoke(app, ["aws", "ws", "upload", str(local_file)])
    assert result.exit_code == 1
    assert "Error uploading" in result.output
    # Verify S3 cleanup was called despite the failure
    mock_s3_rm.assert_called_once()


def test_upload_chowns_file_not_directory(mocker, tmp_path):
    """chown should target the uploaded file, not the destination directory."""
    local_file = tmp_path / "data.nc"
    local_file.write_text("data")

    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.uuid.uuid4", return_value=type("", (), {"hex": "abcdef123456"})())
    mocker.patch("climorc.aws.ws.s3_cp")
    mock_ssm = mocker.patch("climorc.aws.ws.ssm_send_shell_command", return_value="cmd-123")
    mocker.patch("climorc.aws.ws.ssm_wait_for_command", return_value="Success")
    mocker.patch("climorc.aws.ws.s3_rm")

    result = runner.invoke(app, ["aws", "ws", "upload", str(local_file), "/etc/"])
    assert result.exit_code == 0
    commands = mock_ssm.call_args[0][1]
    chown_cmd = [c for c in commands if "chown" in c][0]
    # Must chown /etc/data.nc, NOT /etc/
    assert "/etc/data.nc" in chown_cmd
    assert chown_cmd.endswith("/etc/data.nc")


def test_upload_dir_copies_into_subdir(mocker, tmp_path):
    """Uploading a directory should s3 cp into dest/dirname/, not dest/ directly."""
    local_dir = tmp_path / "my_data"
    local_dir.mkdir()
    (local_dir / "file.txt").write_text("content")

    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_s3_bucket_from_cluster", return_value="my-bucket")
    mocker.patch("climorc.aws.ws.uuid.uuid4", return_value=type("", (), {"hex": "abcdef123456"})())
    mocker.patch("climorc.aws.ws.s3_cp")
    mock_ssm = mocker.patch("climorc.aws.ws.ssm_send_shell_command", return_value="cmd-123")
    mocker.patch("climorc.aws.ws.ssm_wait_for_command", return_value="Success")
    mocker.patch("climorc.aws.ws.s3_rm")

    result = runner.invoke(app, ["aws", "ws", "upload", str(local_dir), "/shared/"])
    assert result.exit_code == 0
    commands = mock_ssm.call_args[0][1]
    # s3 cp dest should include the directory name
    s3_cmd = [c for c in commands if "s3 cp" in c][0]
    assert "/shared/my_data/" in s3_cmd
    # mkdir should create the full path including dir name
    mkdir_cmd = [c for c in commands if "mkdir" in c][0]
    assert "/shared/my_data/" in mkdir_cmd
    # chown should target the uploaded dir, not the parent
    chown_cmd = [c for c in commands if "chown" in c][0]
    assert "/shared/my_data" in chown_cmd
    assert chown_cmd.endswith("/shared/my_data")


# --- setup-claude ---


def test_setup_claude_success(mocker, tmp_path):
    # Create fake credential files
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    creds_file = claude_dir / ".credentials.json"
    creds_file.write_text('{"token": "fake"}')

    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.make_aws_env", return_value={"AWS_PROFILE": "test"})
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws123")
    mocker.patch("climorc.aws.ws.ssm_send_shell_command", return_value="cmd-123")
    mocker.patch("climorc.aws.ws.ssm_get_command_status", return_value="Success")
    mocker.patch("climorc.aws.ws.time.sleep")
    # Override Path.home() to use our tmp_path
    mocker.patch.object(Path, "home", return_value=tmp_path)

    result = runner.invoke(app, ["aws", "ws", "setup-claude", "test-ws"])
    assert result.exit_code == 0
    assert "credentials copied" in result.output.lower() or "Claude credentials" in result.output


def test_setup_claude_no_creds(mocker, tmp_path):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    # Override Path.home() to a tmp dir without credentials
    mocker.patch.object(Path, "home", return_value=tmp_path)

    result = runner.invoke(app, ["aws", "ws", "setup-claude", "test-ws"])
    assert result.exit_code == 1
    assert "No local Claude credentials" in result.output


# --- mount / unmount / list-buckets ---


def test_mount_bucket_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-0abc")

    captured = {}

    def fake_ssh(instance_id, user, command, region, profile):
        captured["command"] = command
        captured["instance_id"] = instance_id
        return SimpleNamespace(returncode=0, stdout="Mounted", stderr="")

    mocker.patch("climorc.aws.ws.ssm_ssh_remote_command", side_effect=fake_ssh)

    result = runner.invoke(app, ["aws", "ws", "mount", "myorg-cesm-data"])
    assert result.exit_code == 0
    assert captured["instance_id"] == "i-0abc"
    script = _decode_remote_script(captured["command"])
    # Required mount → fatal on failure, mounts via s3fs, persists in fstab.
    assert "s3fs myorg-cesm-data" in script
    assert "exit 1" in script
    assert "/etc/fstab" in script


def test_mount_bucket_failure_exits_nonzero(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-0abc")
    mocker.patch(
        "climorc.aws.ws.ssm_ssh_remote_command",
        return_value=SimpleNamespace(returncode=1, stdout="", stderr="bucket not found"),
    )

    result = runner.invoke(app, ["aws", "ws", "mount", "nope-bucket"])
    assert result.exit_code == 1


def test_mount_bucket_not_found(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value=None)

    result = runner.invoke(app, ["aws", "ws", "mount", "some-bucket"])
    assert result.exit_code == 1
    assert "not found" in result.output


def test_unmount_bucket_success(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    mocker.patch("climorc.aws.ws.check_ssm_plugin_installed", return_value=True)
    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-0abc")

    captured = {}
    mocker.patch(
        "climorc.aws.ws.ssm_ssh_remote_command",
        side_effect=lambda *a, **k: (
            captured.update(command=a[2]) or SimpleNamespace(returncode=0, stdout="", stderr="")
        ),
    )

    result = runner.invoke(app, ["aws", "ws", "unmount", "some-bucket"])
    assert result.exit_code == 0
    script = _decode_remote_script(captured["command"])
    assert "fusermount -u /home/ubuntu/some-bucket" in script
    assert "grep -v ' /home/ubuntu/some-bucket ' /etc/fstab" in script


def test_list_buckets(mocker):
    mocker.patch("climorc.aws.ws.check_aws_authentication")
    result = runner.invoke(app, ["aws", "ws", "list-buckets"])
    assert result.exit_code == 0
    assert "myorg-cesm-data" in result.output
    assert "delta-dev" in result.output
