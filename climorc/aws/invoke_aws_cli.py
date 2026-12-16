"""Climorc-specific AWS CLI subprocess invocations."""

import json
import subprocess
import time

from climorc.aws import AWS_DEFAULT_KEY_NAME, AWS_WS_TAG_KEY, AWS_WS_TAG_VALUE
from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.utils.paths import own_tool


def start_ec2_instance(instance_id: str, region: str, env: dict[str, str]) -> None:
    """Start a stopped EC2 instance."""
    try:
        subprocess.run(
            ["aws", "ec2", "start-instances", "--instance-ids", instance_id, "--region", region],
            check=True,
            env=env,
            capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to start EC2 instance '{instance_id}': {e}") from e


def wait_for_ec2_instance_running(instance_id: str, region: str, env: dict[str, str]) -> None:
    """Wait for an EC2 instance to be running."""
    try:
        subprocess.run(
            [
                "aws",
                "ec2",
                "wait",
                "instance-running",
                "--instance-ids",
                instance_id,
                "--region",
                region,
            ],
            check=True,
            env=env,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed waiting for EC2 instance '{instance_id}': {e}") from e


def find_latest_ubuntu_ami(region: str, env: dict[str, str]) -> str | None:
    """Find the latest Ubuntu 24.04 LTS AMI ID. Returns None if not found."""
    try:
        result = subprocess.run(
            [
                "aws",
                "ec2",
                "describe-images",
                "--owners",
                "099720109477",
                "--filters",
                "Name=name,Values=ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*",
                "Name=state,Values=available",
                "--query",
                "sort_by(Images, &CreationDate)[-1].ImageId",
                "--output",
                "text",
                "--region",
                region,
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        ami_id = result.stdout.strip()
        return ami_id if ami_id and ami_id != "None" else None
    except subprocess.CalledProcessError:
        return None


def create_workstation_ec2_instance(
    machine_name: str,
    ami_id: str,
    instance_type: str,
    subnet_id: str,
    security_group_id: str,
    user_data_b64: str,
    region: str,
    env: dict[str, str],
) -> str:
    """Create a workstation EC2 instance. Returns the instance ID."""
    tags = (
        f"ResourceType=instance,Tags=["
        f"{{Key=Name,Value={machine_name}}},"
        f"{{Key={AWS_WS_TAG_KEY},Value={AWS_WS_TAG_VALUE}}}]"
    )
    try:
        result = subprocess.run(
            [
                "aws",
                "ec2",
                "run-instances",
                "--image-id",
                ami_id,
                "--instance-type",
                instance_type,
                "--key-name",
                AWS_DEFAULT_KEY_NAME,
                "--subnet-id",
                subnet_id,
                "--security-group-ids",
                security_group_id,
                "--no-associate-public-ip-address",
                "--user-data",
                user_data_b64,
                "--tag-specifications",
                tags,
                "--iam-instance-profile",
                f"Name={settings.aws.iam_instance_profile}",
                "--block-device-mappings",
                f'[{{"DeviceName":"/dev/sda1","Ebs":{{"VolumeSize":{settings.aws.ws_ebs_volume_size},"VolumeType":"gp3","DeleteOnTermination":true}}}}]',
                "--query",
                "Instances[0].InstanceId",
                "--output",
                "text",
                "--region",
                region,
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to create workstation '{machine_name}': {e}") from e


def stop_ec2_instance(instance_id: str, region: str, env: dict[str, str]) -> None:
    """Stop an EC2 instance."""
    try:
        subprocess.run(
            ["aws", "ec2", "stop-instances", "--instance-ids", instance_id, "--region", region],
            check=True,
            env=env,
            capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to stop EC2 instance '{instance_id}': {e}") from e


def terminate_ec2_instance(instance_id: str, region: str, env: dict[str, str]) -> None:
    """Terminate an EC2 instance."""
    try:
        subprocess.run(
            ["aws", "ec2", "terminate-instances", "--instance-ids", instance_id, "--region", region],
            check=True,
            env=env,
            capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to terminate EC2 instance '{instance_id}': {e}") from e


def modify_ec2_instance_type(instance_id: str, instance_type: str, region: str, env: dict[str, str]) -> None:
    """Change the instance type of a stopped EC2 instance."""
    try:
        subprocess.run(
            [
                "aws",
                "ec2",
                "modify-instance-attribute",
                "--instance-id",
                instance_id,
                "--instance-type",
                json.dumps({"Value": instance_type}),
                "--region",
                region,
            ],
            check=True,
            env=env,
            capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to modify instance type for '{instance_id}': {e}") from e


def list_workstation_instances(region: str, env: dict[str, str]) -> str:
    """List workstation instances. Returns table output string."""
    try:
        result = subprocess.run(
            [
                "aws",
                "ec2",
                "describe-instances",
                "--filters",
                f"Name=tag:{AWS_WS_TAG_KEY},Values={AWS_WS_TAG_VALUE}",
                "--query",
                "Reservations[*].Instances[*].[Tags[?Key=='Name'].Value|[0],InstanceId,State.Name,InstanceType]",
                "--output",
                "table",
                "--region",
                region,
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        return result.stdout
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list workstation instances: {e}") from e


def list_cesm_amis(region: str, env: dict[str, str]) -> str:
    """List CESM ParallelCluster AMIs. Returns table output string."""
    try:
        result = subprocess.run(
            [
                "aws",
                "ec2",
                "describe-images",
                "--owners",
                "self",
                "--filters",
                "Name=name,Values=cesm-parallelcluster-*",
                "--query",
                "Images[*].[ImageId,Name,CreationDate,State]",
                "--output",
                "table",
                "--region",
                region,
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        return result.stdout
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list CESM AMIs: {e}") from e


def describe_pcluster(cluster_name: str, region: str, env: dict[str, str]) -> dict:
    """Describe a ParallelCluster. Returns parsed JSON dict."""
    try:
        result = subprocess.run(
            [own_tool("pcluster"), "describe-cluster", "--cluster-name", cluster_name, "--region", region],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        return json.loads(result.stdout)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to describe cluster '{cluster_name}': {e}") from e


def ssm_send_shell_command(instance_id: str, commands: list[str], region: str, env: dict[str, str]) -> str:
    """Send a shell command via SSM. Returns the command ID."""
    try:
        result = subprocess.run(
            [
                "aws",
                "ssm",
                "send-command",
                "--instance-ids",
                instance_id,
                "--document-name",
                "AWS-RunShellScript",
                "--parameters",
                f"commands={json.dumps(commands)}",
                "--region",
                region,
                "--query",
                "Command.CommandId",
                "--output",
                "text",
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to send SSM command to '{instance_id}': {e}") from e


def ssm_get_command_status(command_id: str, instance_id: str, region: str, env: dict[str, str]) -> str:
    """Get the status of an SSM command invocation. Returns status string."""
    try:
        result = subprocess.run(
            [
                "aws",
                "ssm",
                "get-command-invocation",
                "--command-id",
                command_id,
                "--instance-id",
                instance_id,
                "--region",
                region,
                "--query",
                "Status",
                "--output",
                "text",
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to get SSM command status for '{command_id}': {e}") from e


def ssm_get_command_output(command_id: str, instance_id: str, region: str, env: dict[str, str]) -> dict[str, str]:
    """Get the full output of an SSM command invocation. Returns dict with status, stdout, stderr."""
    try:
        result = subprocess.run(
            [
                "aws",
                "ssm",
                "get-command-invocation",
                "--command-id",
                command_id,
                "--instance-id",
                instance_id,
                "--region",
                region,
                "--output",
                "json",
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        data = json.loads(result.stdout)
        return {
            "status": data.get("Status", ""),
            "stdout": data.get("StandardOutputContent", ""),
            "stderr": data.get("StandardErrorContent", ""),
        }
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return {"status": "", "stdout": "", "stderr": ""}


def s3_cp(source: str, dest: str, region: str, env: dict[str, str], recursive: bool = False) -> None:
    """Copy files to/from S3 via 'aws s3 cp'."""
    cmd = ["aws", "s3", "cp", source, dest, "--region", region]
    if recursive:
        cmd.append("--recursive")
    try:
        subprocess.run(cmd, check=True, env=env, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        detail = e.stderr.strip() if e.stderr else str(e)
        raise ClimorcError(f"S3 copy failed ({source} -> {dest}): {detail}") from e


def s3_rm(path: str, region: str, env: dict[str, str], recursive: bool = False) -> None:
    """Remove files from S3 via 'aws s3 rm'."""
    cmd = ["aws", "s3", "rm", path, "--region", region]
    if recursive:
        cmd.append("--recursive")
    try:
        subprocess.run(cmd, check=True, env=env, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        detail = e.stderr.strip() if e.stderr else str(e)
        raise ClimorcError(f"S3 remove failed ({path}): {detail}") from e


_SSM_TERMINAL_STATES = {"Success", "Failed", "TimedOut", "Cancelled", "Cancelling"}


def ssm_wait_for_command(
    command_id: str, instance_id: str, region: str, env: dict[str, str], timeout: int = 300, poll_interval: int = 3
) -> str:
    """Poll SSM command status until it reaches a terminal state.

    Returns the terminal status string on success ("Success").
    Raises ClimorcError on failure, timeout, or other non-success terminal states.
    Includes command stdout/stderr in the error message on failure.
    """
    deadline = time.monotonic() + timeout
    while True:
        status = ssm_get_command_status(command_id, instance_id, region, env)
        if status in _SSM_TERMINAL_STATES:
            if status == "Success":
                return status
            output = ssm_get_command_output(command_id, instance_id, region, env)
            detail = ""
            if output["stderr"]:
                detail += f"\nSTDERR: {output['stderr'].strip()}"
            if output["stdout"]:
                detail += f"\nSTDOUT: {output['stdout'].strip()}"
            raise ClimorcError(f"SSM command {command_id} ended with status: {status}{detail}")
        if time.monotonic() >= deadline:
            raise ClimorcError(f"SSM command {command_id} timed out after {timeout}s (last status: {status})")
        time.sleep(poll_interval)


def aws_list_instance_type_offerings(az: str, region: str, env: dict[str, str]) -> set[str]:
    """Instance types actually offered in an availability zone.

    The AWS counterpart of ``gcp_list_machine_types``, and live for the same reason:
    which types an AZ offers is large, changes, and cannot express a stockout at all,
    so a checked-in table would be a cache pretending to be truth (#224).
    """
    try:
        result = subprocess.run(
            [
                "aws",
                "ec2",
                "describe-instance-type-offerings",
                "--location-type",
                "availability-zone",
                "--filters",
                f"Name=location,Values={az}",
                "--region",
                region,
                "--query",
                "InstanceTypeOfferings[].InstanceType",
                "--output",
                "text",
            ],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list instance types in {az}: {e.stderr or e}") from e
    return {tok.strip() for tok in result.stdout.split() if tok.strip()}


def newest_cesm_ami(region: str, env: dict[str, str]) -> str:
    """ID of the newest available CESM AMI this account owns in ``region``, or ``""``."""
    result = subprocess.run(
        [
            "aws",
            "ec2",
            "describe-images",
            "--owners",
            "self",
            "--filters",
            "Name=name,Values=cesm-parallelcluster-*",
            "Name=state,Values=available",
            "--query",
            "sort_by(Images, &CreationDate)[-1].ImageId",
            "--output",
            "text",
            "--region",
            region,
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    ami = result.stdout.strip()
    return ami if ami.startswith("ami-") else ""


def aws_list_zones(region: str, env: dict[str, str]) -> list[str]:
    """The available availability zones of a region (no Local or Wavelength zones)."""
    try:
        result = subprocess.run(
            [
                "aws",
                "ec2",
                "describe-availability-zones",
                "--region",
                region,
                "--filters",
                "Name=zone-type,Values=availability-zone",
                "Name=state,Values=available",
                "--query",
                "AvailabilityZones[].ZoneName",
                "--output",
                "text",
            ],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list availability zones in {region}: {e.stderr or e}") from e
    return sorted(result.stdout.split())
