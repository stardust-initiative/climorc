"""AWS resource query helpers."""

import json
import os
import subprocess

from climorc.aws import AWS_WS_TAG_KEY, AWS_WS_TAG_VALUE
from climorc.config import settings
from climorc.utils.console import console
from climorc.utils.paths import own_tool


def make_aws_env(profile: str, region: str) -> dict[str, str]:
    """Build an environment dict for AWS CLI/SDK subprocess calls.

    An empty ``profile`` selects the default credential chain (env vars, then the
    EC2 instance role) instead of a named profile — this is how climorc runs on an
    analysis workstation, which authenticates via its attached IAM role rather than
    copied credentials. Any inherited ``AWS_PROFILE`` is cleared so it can't shadow
    the instance role.
    """
    env = os.environ.copy()
    if profile:
        env["AWS_PROFILE"] = profile
    else:
        env.pop("AWS_PROFILE", None)
    env["AWS_DEFAULT_REGION"] = region
    return env


def get_parallelcluster_head_node_ip(cluster_name: str, region: str, profile: str) -> str | None:
    """Get the head node IP address for a ParallelCluster."""
    try:
        env = make_aws_env(profile, region)

        result = subprocess.run(
            [own_tool("pcluster"), "describe-cluster", "--cluster-name", cluster_name, "--region", region],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )

        cluster_info = json.loads(result.stdout)
        head_node = cluster_info.get("headNode", {})
        public_ip = head_node.get("publicIpAddress")

        if public_ip:
            return public_ip

        instance_id = head_node.get("instanceId")
        if instance_id:
            ec2_result = subprocess.run(
                [
                    "aws",
                    "ec2",
                    "describe-instances",
                    "--instance-ids",
                    instance_id,
                    "--region",
                    region,
                    "--query",
                    "Reservations[0].Instances[0].PublicIpAddress",
                    "--output",
                    "text",
                ],
                capture_output=True,
                text=True,
                check=True,
                env=env,
            )
            return ec2_result.stdout.strip() if ec2_result.stdout.strip() != "None" else None

        return None

    except subprocess.CalledProcessError as e:
        console.print(f"[red]Error getting cluster info: {e}[/red]")
        return None
    except (json.JSONDecodeError, KeyError) as e:
        console.print(f"[red]Error parsing cluster info: {e}[/red]")
        return None


def get_parallelcluster_head_node_instance_id(cluster_name: str, region: str, profile: str) -> str | None:
    """Get the head node instance ID for a ParallelCluster.

    Resolves via EC2 instance tags first — ParallelCluster tags the head node with
    ``parallelcluster:cluster-name`` + ``parallelcluster:node-type=HeadNode`` — which
    needs only ``ec2:DescribeInstances``. That is what lets climorc open an SSM session
    to the head node from an analysis workstation whose IAM role lacks the
    CloudFormation permissions ``pcluster describe-cluster`` requires. Falls back to
    ``pcluster`` (broader perms) if the tag lookup finds nothing.
    """
    env = make_aws_env(profile, region)

    try:
        tag_result = subprocess.run(
            [
                "aws",
                "ec2",
                "describe-instances",
                "--filters",
                f"Name=tag:parallelcluster:cluster-name,Values={cluster_name}",
                "Name=tag:parallelcluster:node-type,Values=HeadNode",
                "Name=instance-state-name,Values=pending,running",
                "--query",
                "Reservations[0].Instances[0].InstanceId",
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
        instance_id = tag_result.stdout.strip()
        if instance_id and instance_id != "None":
            return instance_id
    except subprocess.CalledProcessError:
        pass  # Fall through to pcluster.

    try:
        result = subprocess.run(
            [own_tool("pcluster"), "describe-cluster", "--cluster-name", cluster_name, "--region", region],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )

        cluster_info = json.loads(result.stdout)
        head_node = cluster_info.get("headNode", {})
        return head_node.get("instanceId")

    except subprocess.CalledProcessError as e:
        console.print(f"[red]Error getting cluster info: {e}[/red]")
        return None
    except (json.JSONDecodeError, KeyError) as e:
        console.print(f"[red]Error parsing cluster info: {e}[/red]")
        return None


def get_aws_workstation_instance_id(machine_name: str, region: str, profile: str) -> str | None:
    """Get the instance ID of an AWS workstation.

    Excludes instances in 'terminated' or 'shutting-down' states.
    """
    try:
        env = make_aws_env(profile, region)

        cmd = [
            "aws",
            "ec2",
            "describe-instances",
            "--filters",
            f"Name=tag:Name,Values={machine_name}",
            f"Name=tag:{AWS_WS_TAG_KEY},Values={AWS_WS_TAG_VALUE}",
            "Name=instance-state-name,Values=pending,running,stopping,stopped",
            "--query",
            "Reservations[0].Instances[0].InstanceId",
            "--output",
            "text",
            "--region",
            region,
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, check=True, env=env)
        instance_id = result.stdout.strip()
        return instance_id if instance_id and instance_id != "None" else None

    except subprocess.CalledProcessError:
        return None


def get_aws_vpc_and_subnet_from_cluster(
    cluster_name: str, region: str, profile: str
) -> tuple[str | None, str | None, str | None]:
    """Get VPC ID, subnet ID, and security group from an existing ParallelCluster."""
    try:
        env = make_aws_env(profile, region)

        result = subprocess.run(
            [own_tool("pcluster"), "describe-cluster", "--cluster-name", cluster_name, "--region", region],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )

        cluster_info = json.loads(result.stdout)
        head_node = cluster_info.get("headNode", {})
        instance_id = head_node.get("instanceId")

        if not instance_id:
            return None, None, None

        ec2_cmd = [
            "aws",
            "ec2",
            "describe-instances",
            "--instance-ids",
            instance_id,
            "--query",
            "Reservations[0].Instances[0].[VpcId,SubnetId,SecurityGroups[0].GroupId]",
            "--output",
            "text",
            "--region",
            region,
        ]
        ec2_result = subprocess.run(ec2_cmd, capture_output=True, text=True, check=True, env=env)
        parts = ec2_result.stdout.strip().split()
        if len(parts) >= 3:
            return parts[0], parts[1], parts[2]
        return None, None, None

    except subprocess.CalledProcessError:
        return None, None, None


def get_aws_private_subnet_with_nat(vpc_id: str, region: str, profile: str) -> str | None:
    """Find a private subnet (no public IP on launch) with NAT egress in the VPC.

    Workstations launch here so they have no public IP (hardening) yet still reach
    the internet and SSM endpoints via the NAT gateway. Returns the first matching
    subnet ID, or None if the VPC has no private subnet with a default NAT route.
    """
    try:
        env = make_aws_env(profile, region)

        subnets_result = subprocess.run(
            [
                "aws",
                "ec2",
                "describe-subnets",
                "--region",
                region,
                "--filters",
                f"Name=vpc-id,Values={vpc_id}",
                "Name=map-public-ip-on-launch,Values=false",
                "--query",
                "Subnets[].SubnetId",
                "--output",
                "text",
            ],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )

        for subnet_id in subnets_result.stdout.split():
            rt_result = subprocess.run(
                [
                    "aws",
                    "ec2",
                    "describe-route-tables",
                    "--region",
                    region,
                    "--filters",
                    f"Name=association.subnet-id,Values={subnet_id}",
                    "--query",
                    "RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'].NatGatewayId",
                    "--output",
                    "text",
                ],
                capture_output=True,
                text=True,
                check=True,
                env=env,
            )
            nat = rt_result.stdout.strip()
            if nat and nat != "None":
                return subnet_id
        return None

    except subprocess.CalledProcessError:
        return None


def get_aws_s3_bucket_from_cluster(cluster_name: str, region: str, profile: str) -> str | None:
    """Get the S3 bucket associated with the ParallelCluster FSx filesystem."""
    try:
        return settings.aws.s3_bucket
    except Exception:
        return None


def get_aws_workstation_state(machine_name: str, region: str, profile: str) -> tuple[str | None, str | None]:
    """Get the state and instance ID of an AWS workstation.

    Returns (state, instance_id) or (None, None) if not found.
    State can be: pending, running, stopping, stopped.
    Excludes instances in 'terminated' or 'shutting-down' states.
    """
    try:
        env = make_aws_env(profile, region)

        cmd = [
            "aws",
            "ec2",
            "describe-instances",
            "--filters",
            f"Name=tag:Name,Values={machine_name}",
            f"Name=tag:{AWS_WS_TAG_KEY},Values={AWS_WS_TAG_VALUE}",
            "Name=instance-state-name,Values=pending,running,stopping,stopped",
            "--query",
            "Reservations[0].Instances[0].[State.Name,InstanceId]",
            "--output",
            "text",
            "--region",
            region,
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, check=True, env=env)
        parts = result.stdout.strip().split("\t")
        if len(parts) >= 2 and parts[0] != "None":
            state = parts[0]
            instance_id = parts[1] if parts[1] != "None" else None
            return state, instance_id
        return None, None

    except subprocess.CalledProcessError:
        return None, None
