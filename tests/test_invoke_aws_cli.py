"""Tests for climorc.aws.invoke_aws_cli — climorc-specific AWS CLI invocations."""

import subprocess

import pytest

from climorc.exceptions import ClimorcError
from tests.conftest import make_subprocess_result

# --- start_ec2_instance ---


def test_start_ec2_instance_calls_correct_command(mocker):
    from climorc.aws.invoke_aws_cli import start_ec2_instance

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    env = {"AWS_PROFILE": "p"}
    start_ec2_instance("i-abc123", "eu-north-1", env)
    mock_run.assert_called_once_with(
        ["aws", "ec2", "start-instances", "--instance-ids", "i-abc123", "--region", "eu-north-1"],
        check=True,
        env=env,
        capture_output=True,
    )


def test_start_ec2_instance_propagates_error(mocker):
    from climorc.aws.invoke_aws_cli import start_ec2_instance

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError):
        start_ec2_instance("i-abc123", "eu-north-1", {})


# --- wait_for_ec2_instance_running ---


def test_wait_for_ec2_instance_running_success(mocker):
    from climorc.aws.invoke_aws_cli import wait_for_ec2_instance_running

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    wait_for_ec2_instance_running("i-123", "eu-north-1", {"AWS_PROFILE": "p"})
    assert mock_run.call_count == 1


def test_wait_for_ec2_instance_running_failure(mocker):
    from climorc.aws.invoke_aws_cli import wait_for_ec2_instance_running

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError):
        wait_for_ec2_instance_running("i-123", "eu-north-1", {"AWS_PROFILE": "p"})


# --- find_latest_ubuntu_ami ---


def test_find_latest_ubuntu_ami_found(mocker):
    from climorc.aws.invoke_aws_cli import find_latest_ubuntu_ami

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="ami-0123456789abcdef0\n"),
    )
    assert find_latest_ubuntu_ami("eu-north-1", {}) == "ami-0123456789abcdef0"


def test_find_latest_ubuntu_ami_not_found(mocker):
    from climorc.aws.invoke_aws_cli import find_latest_ubuntu_ami

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="None\n"),
    )
    assert find_latest_ubuntu_ami("eu-north-1", {}) is None


def test_find_latest_ubuntu_ami_error(mocker):
    from climorc.aws.invoke_aws_cli import find_latest_ubuntu_ami

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    assert find_latest_ubuntu_ami("eu-north-1", {}) is None


# --- create_workstation_ec2_instance ---


def test_create_workstation_ec2_instance_returns_id(mocker):
    from climorc.aws.invoke_aws_cli import create_workstation_ec2_instance

    mock_run = mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="i-new123\n"),
    )
    instance_id = create_workstation_ec2_instance(
        "test-ws", "ami-123", "t3.xlarge", "subnet-abc", "sg-def", "dXNlcmRhdGE=", "eu-north-1", {}
    )
    assert instance_id == "i-new123"
    args = mock_run.call_args[0][0]
    assert "--no-associate-public-ip-address" in args


# --- stop_ec2_instance ---


def test_stop_ec2_instance_calls_correct_command(mocker):
    from climorc.aws.invoke_aws_cli import stop_ec2_instance

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    env = {"AWS_PROFILE": "p"}
    stop_ec2_instance("i-abc123", "eu-north-1", env)
    mock_run.assert_called_once_with(
        ["aws", "ec2", "stop-instances", "--instance-ids", "i-abc123", "--region", "eu-north-1"],
        check=True,
        env=env,
        capture_output=True,
    )


def test_stop_ec2_instance_propagates_error(mocker):
    from climorc.aws.invoke_aws_cli import stop_ec2_instance

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError):
        stop_ec2_instance("i-abc123", "eu-north-1", {})


# --- terminate_ec2_instance ---


def test_terminate_ec2_instance_calls_correct_command(mocker):
    from climorc.aws.invoke_aws_cli import terminate_ec2_instance

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    env = {"AWS_PROFILE": "p"}
    terminate_ec2_instance("i-abc123", "eu-north-1", env)
    mock_run.assert_called_once_with(
        ["aws", "ec2", "terminate-instances", "--instance-ids", "i-abc123", "--region", "eu-north-1"],
        check=True,
        env=env,
        capture_output=True,
    )


def test_terminate_ec2_instance_propagates_error(mocker):
    from climorc.aws.invoke_aws_cli import terminate_ec2_instance

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError):
        terminate_ec2_instance("i-abc123", "eu-north-1", {})


# --- modify_ec2_instance_type ---


def test_modify_ec2_instance_type_calls_correct_command(mocker):
    import json

    from climorc.aws.invoke_aws_cli import modify_ec2_instance_type

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    env = {"AWS_PROFILE": "p"}
    modify_ec2_instance_type("i-abc123", "t3.2xlarge", "eu-north-1", env)
    mock_run.assert_called_once_with(
        [
            "aws",
            "ec2",
            "modify-instance-attribute",
            "--instance-id",
            "i-abc123",
            "--instance-type",
            json.dumps({"Value": "t3.2xlarge"}),
            "--region",
            "eu-north-1",
        ],
        check=True,
        env=env,
        capture_output=True,
    )


def test_modify_ec2_instance_type_propagates_error(mocker):
    from climorc.aws.invoke_aws_cli import modify_ec2_instance_type

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError):
        modify_ec2_instance_type("i-abc123", "t3.2xlarge", "eu-north-1", {})


# --- list_workstation_instances ---


def test_list_workstation_instances_returns_stdout(mocker):
    from climorc.aws.invoke_aws_cli import list_workstation_instances

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="table output\n"),
    )
    result = list_workstation_instances("eu-north-1", {})
    assert result == "table output\n"


# --- list_cesm_amis ---


def test_list_cesm_amis_returns_stdout(mocker):
    from climorc.aws.invoke_aws_cli import list_cesm_amis

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="ami table\n"),
    )
    result = list_cesm_amis("eu-north-1", {})
    assert result == "ami table\n"


# --- describe_pcluster ---


def test_describe_pcluster_returns_parsed_dict(mocker):
    import json

    from climorc.aws.invoke_aws_cli import describe_pcluster

    cluster_data = {"clusterStatus": "CREATE_COMPLETE", "region": "eu-north-1"}
    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout=json.dumps(cluster_data)),
    )
    result = describe_pcluster("cesm-cluster", "eu-north-1", {})
    assert result == cluster_data


def test_describe_pcluster_propagates_error(mocker):
    from climorc.aws.invoke_aws_cli import describe_pcluster

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "pcluster"),
    )
    with pytest.raises(ClimorcError):
        describe_pcluster("cesm-cluster", "eu-north-1", {})


# --- ssm_send_shell_command ---


def test_ssm_send_shell_command_returns_command_id(mocker):
    from climorc.aws.invoke_aws_cli import ssm_send_shell_command

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="cmd-abc123\n"),
    )
    result = ssm_send_shell_command("i-abc123", ["echo hello"], "eu-north-1", {})
    assert result == "cmd-abc123"


# --- ssm_get_command_status ---


def test_ssm_get_command_status_returns_status(mocker):
    from climorc.aws.invoke_aws_cli import ssm_get_command_status

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="Success\n"),
    )
    result = ssm_get_command_status("cmd-abc123", "i-abc123", "eu-north-1", {})
    assert result == "Success"


# --- s3_cp ---


def test_s3_cp_calls_correct_command(mocker):
    from climorc.aws.invoke_aws_cli import s3_cp

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    env = {"AWS_PROFILE": "p"}
    s3_cp("localfile", "s3://bucket/key", "eu-north-1", env)
    mock_run.assert_called_once_with(
        ["aws", "s3", "cp", "localfile", "s3://bucket/key", "--region", "eu-north-1"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )


def test_s3_cp_recursive(mocker):
    from climorc.aws.invoke_aws_cli import s3_cp

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    s3_cp("localdir", "s3://bucket/prefix", "eu-north-1", {}, recursive=True)
    args = mock_run.call_args[0][0]
    assert "--recursive" in args


def test_s3_cp_propagates_error(mocker):
    from climorc.aws.invoke_aws_cli import s3_cp

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError, match="S3 copy failed"):
        s3_cp("localfile", "s3://bucket/key", "eu-north-1", {})


# --- s3_rm ---


def test_s3_rm_calls_correct_command(mocker):
    from climorc.aws.invoke_aws_cli import s3_rm

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    env = {"AWS_PROFILE": "p"}
    s3_rm("s3://bucket/key", "eu-north-1", env)
    mock_run.assert_called_once_with(
        ["aws", "s3", "rm", "s3://bucket/key", "--region", "eu-north-1"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )


def test_s3_rm_recursive(mocker):
    from climorc.aws.invoke_aws_cli import s3_rm

    mock_run = mocker.patch("climorc.aws.invoke_aws_cli.subprocess.run")
    s3_rm("s3://bucket/prefix/", "eu-north-1", {}, recursive=True)
    args = mock_run.call_args[0][0]
    assert "--recursive" in args


def test_s3_rm_propagates_error(mocker):
    from climorc.aws.invoke_aws_cli import s3_rm

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    with pytest.raises(ClimorcError, match="S3 remove failed"):
        s3_rm("s3://bucket/key", "eu-north-1", {})


# --- ssm_get_command_output ---


def test_ssm_get_command_output_returns_full_output(mocker):
    import json

    from climorc.aws.invoke_aws_cli import ssm_get_command_output

    output_data = {
        "Status": "Failed",
        "StandardOutputContent": "some output",
        "StandardErrorContent": "permission denied",
    }
    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        return_value=make_subprocess_result(stdout=json.dumps(output_data)),
    )
    result = ssm_get_command_output("cmd-123", "i-123", "eu-north-1", {})
    assert result["status"] == "Failed"
    assert result["stdout"] == "some output"
    assert result["stderr"] == "permission denied"


def test_ssm_get_command_output_returns_empty_on_error(mocker):
    from climorc.aws.invoke_aws_cli import ssm_get_command_output

    mocker.patch(
        "climorc.aws.invoke_aws_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    result = ssm_get_command_output("cmd-123", "i-123", "eu-north-1", {})
    assert result == {"status": "", "stdout": "", "stderr": ""}


# --- ssm_wait_for_command ---


def test_ssm_wait_for_command_success(mocker):
    from climorc.aws.invoke_aws_cli import ssm_wait_for_command

    mocker.patch(
        "climorc.aws.invoke_aws_cli.ssm_get_command_status",
        side_effect=["InProgress", "InProgress", "Success"],
    )
    mocker.patch("climorc.aws.invoke_aws_cli.time.sleep")
    result = ssm_wait_for_command("cmd-123", "i-123", "eu-north-1", {})
    assert result == "Success"


def test_ssm_wait_for_command_failure_includes_output(mocker):
    from climorc.aws.invoke_aws_cli import ssm_wait_for_command

    mocker.patch(
        "climorc.aws.invoke_aws_cli.ssm_get_command_status",
        side_effect=["InProgress", "Failed"],
    )
    mocker.patch(
        "climorc.aws.invoke_aws_cli.ssm_get_command_output",
        return_value={"status": "Failed", "stdout": "", "stderr": "aws: command not found"},
    )
    mocker.patch("climorc.aws.invoke_aws_cli.time.sleep")
    with pytest.raises(ClimorcError, match="ended with status: Failed") as exc_info:
        ssm_wait_for_command("cmd-123", "i-123", "eu-north-1", {})
    assert "aws: command not found" in str(exc_info.value)


def test_ssm_wait_for_command_timeout(mocker):
    from climorc.aws.invoke_aws_cli import ssm_wait_for_command

    mocker.patch(
        "climorc.aws.invoke_aws_cli.ssm_get_command_status",
        return_value="InProgress",
    )
    mocker.patch("climorc.aws.invoke_aws_cli.time.sleep")
    # Use a very short timeout and mock monotonic to simulate time passing
    call_count = 0
    start_time = 100.0

    def mock_monotonic():
        nonlocal call_count
        call_count += 1
        # First call returns start time, second call returns past deadline
        return start_time + (call_count - 1) * 10

    mocker.patch("climorc.aws.invoke_aws_cli.time.monotonic", side_effect=mock_monotonic)
    with pytest.raises(ClimorcError, match="timed out"):
        ssm_wait_for_command("cmd-123", "i-123", "eu-north-1", {}, timeout=5)
