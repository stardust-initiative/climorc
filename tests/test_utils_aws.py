"""Tests for climorc.aws.query — AWS resource query helpers with mocked subprocess."""

import json
import subprocess
from pathlib import Path

import pytest

from tests.conftest import make_subprocess_result

# --- make_aws_env ---


def test_make_aws_env_sets_profile_and_region(mocker):
    from climorc.aws.query import make_aws_env

    mocker.patch.dict("os.environ", {"HOME": "/home/test"}, clear=True)
    env = make_aws_env("my-profile", "us-west-2")
    assert env["AWS_PROFILE"] == "my-profile"
    assert env["AWS_DEFAULT_REGION"] == "us-west-2"


def test_make_aws_env_preserves_existing_env(mocker):
    from climorc.aws.query import make_aws_env

    mocker.patch.dict("os.environ", {"EXISTING_VAR": "keep-me"}, clear=False)
    env = make_aws_env("prof", "eu-north-1")
    assert env["EXISTING_VAR"] == "keep-me"
    assert env["AWS_PROFILE"] == "prof"


def test_make_aws_env_empty_profile_uses_default_chain(mocker):
    """Empty profile (workstation instance role) must not set AWS_PROFILE."""
    from climorc.aws.query import make_aws_env

    mocker.patch.dict("os.environ", {"AWS_PROFILE": "inherited"}, clear=True)
    env = make_aws_env("", "eu-north-1")
    assert "AWS_PROFILE" not in env  # inherited value cleared, default chain used
    assert env["AWS_DEFAULT_REGION"] == "eu-north-1"


# --- get_parallelcluster_head_node_ip ---


def test_get_head_node_ip_from_public_ip(mocker):
    from climorc.aws.query import get_parallelcluster_head_node_ip

    cluster_json = json.dumps({"headNode": {"publicIpAddress": "1.2.3.4", "instanceId": "i-123"}})
    mocker.patch(
        "climorc.aws.query.subprocess.run",
        return_value=make_subprocess_result(stdout=cluster_json),
    )
    assert get_parallelcluster_head_node_ip("test", "eu-north-1", "acme") == "1.2.3.4"


def test_get_head_node_ip_fallback_to_ec2(mocker):
    from climorc.aws.query import get_parallelcluster_head_node_ip

    cluster_json = json.dumps({"headNode": {"instanceId": "i-123"}})
    mock_run = mocker.patch("climorc.aws.query.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout=cluster_json),
        make_subprocess_result(stdout="5.6.7.8\n"),
    ]
    assert get_parallelcluster_head_node_ip("test", "eu-north-1", "acme") == "5.6.7.8"


def test_get_head_node_ip_ec2_returns_none(mocker):
    from climorc.aws.query import get_parallelcluster_head_node_ip

    cluster_json = json.dumps({"headNode": {"instanceId": "i-123"}})
    mock_run = mocker.patch("climorc.aws.query.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout=cluster_json),
        make_subprocess_result(stdout="None\n"),
    ]
    assert get_parallelcluster_head_node_ip("test", "eu-north-1", "acme") is None


def test_get_head_node_ip_subprocess_error(mocker):
    from climorc.aws.query import get_parallelcluster_head_node_ip

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "pcluster"),
    )
    assert get_parallelcluster_head_node_ip("test", "eu-north-1", "acme") is None


def test_get_head_node_ip_unexpected_error_propagates(mocker):
    from climorc.aws.query import get_parallelcluster_head_node_ip

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        side_effect=RuntimeError("unexpected"),
    )
    with pytest.raises(RuntimeError, match="unexpected"):
        get_parallelcluster_head_node_ip("test", "eu-north-1", "acme")


# --- get_parallelcluster_head_node_instance_id ---


def test_get_head_node_instance_id_via_tags(mocker):
    """Resolves via EC2 tag lookup (ec2:DescribeInstances) without touching pcluster."""
    from climorc.aws.query import get_parallelcluster_head_node_instance_id

    mock_run = mocker.patch(
        "climorc.aws.query.subprocess.run",
        return_value=make_subprocess_result(stdout="i-abc123\n"),
    )
    assert get_parallelcluster_head_node_instance_id("test", "eu-north-1", "acme") == "i-abc123"
    # Only the tag lookup ran; pcluster was never invoked.
    assert mock_run.call_count == 1
    assert mock_run.call_args_list[0].args[0][0] == "aws"


def test_get_head_node_instance_id_falls_back_to_pcluster(mocker):
    """When the tag lookup finds nothing, fall back to pcluster describe-cluster."""
    from climorc.aws.query import get_parallelcluster_head_node_instance_id

    cluster_json = json.dumps({"headNode": {"instanceId": "i-frompc"}})
    mock_run = mocker.patch("climorc.aws.query.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout="None\n"),  # tag lookup: no match
        make_subprocess_result(stdout=cluster_json),  # pcluster fallback
    ]
    assert get_parallelcluster_head_node_instance_id("test", "eu-north-1", "acme") == "i-frompc"
    assert Path(mock_run.call_args_list[1].args[0][0]).name == "pcluster"


def test_get_head_node_instance_id_error(mocker):
    from climorc.aws.query import get_parallelcluster_head_node_instance_id

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "pcluster"),
    )
    assert get_parallelcluster_head_node_instance_id("test", "eu-north-1", "acme") is None


def test_get_head_node_instance_id_unexpected_error_propagates(mocker):
    from climorc.aws.query import get_parallelcluster_head_node_instance_id

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        side_effect=RuntimeError("unexpected"),
    )
    with pytest.raises(RuntimeError, match="unexpected"):
        get_parallelcluster_head_node_instance_id("test", "eu-north-1", "acme")


# --- get_aws_workstation_state ---


def test_get_workstation_state_running(mocker):
    from climorc.aws.query import get_aws_workstation_state

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        return_value=make_subprocess_result(stdout="running\ti-123\n"),
    )
    state, iid = get_aws_workstation_state("test-ws", "eu-north-1", "acme")
    assert state == "running"
    assert iid == "i-123"


def test_get_workstation_state_stopped(mocker):
    from climorc.aws.query import get_aws_workstation_state

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        return_value=make_subprocess_result(stdout="stopped\ti-123\n"),
    )
    state, iid = get_aws_workstation_state("test-ws", "eu-north-1", "acme")
    assert state == "stopped"
    assert iid == "i-123"


def test_get_workstation_state_not_found(mocker):
    from climorc.aws.query import get_aws_workstation_state

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        return_value=make_subprocess_result(stdout="None\n"),
    )
    state, iid = get_aws_workstation_state("test-ws", "eu-north-1", "acme")
    assert state is None
    assert iid is None


def test_get_workstation_state_error(mocker):
    from climorc.aws.query import get_aws_workstation_state

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    state, iid = get_aws_workstation_state("test-ws", "eu-north-1", "acme")
    assert state is None


# --- get_aws_vpc_and_subnet_from_cluster ---


def test_get_vpc_and_subnet(mocker):
    from climorc.aws.query import get_aws_vpc_and_subnet_from_cluster

    cluster_json = json.dumps({"headNode": {"instanceId": "i-123"}})
    mock_run = mocker.patch("climorc.aws.query.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout=cluster_json),
        make_subprocess_result(stdout="vpc-abc subnet-def sg-ghi\n"),
    ]
    vpc, subnet, sg = get_aws_vpc_and_subnet_from_cluster("test", "eu-north-1", "acme")
    assert vpc == "vpc-abc"
    assert subnet == "subnet-def"
    assert sg == "sg-ghi"


def test_get_vpc_and_subnet_no_instance(mocker):
    from climorc.aws.query import get_aws_vpc_and_subnet_from_cluster

    cluster_json = json.dumps({"headNode": {}})
    mocker.patch(
        "climorc.aws.query.subprocess.run",
        return_value=make_subprocess_result(stdout=cluster_json),
    )
    vpc, subnet, sg = get_aws_vpc_and_subnet_from_cluster("test", "eu-north-1", "acme")
    assert vpc is None
    assert subnet is None
    assert sg is None


# --- get_aws_private_subnet_with_nat ---


def test_private_subnet_first_has_nat(mocker):
    from climorc.aws.query import get_aws_private_subnet_with_nat

    mock_run = mocker.patch("climorc.aws.query.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout="subnet-a\tsubnet-b\n"),
        make_subprocess_result(stdout="nat-0123\n"),
    ]
    assert get_aws_private_subnet_with_nat("vpc-1", "eu-north-1", "acme") == "subnet-a"


def test_private_subnet_skips_non_nat(mocker):
    from climorc.aws.query import get_aws_private_subnet_with_nat

    mock_run = mocker.patch("climorc.aws.query.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout="subnet-a\tsubnet-b\n"),
        make_subprocess_result(stdout="None\n"),  # subnet-a routes via IGW, not NAT
        make_subprocess_result(stdout="nat-0456\n"),  # subnet-b has NAT
    ]
    assert get_aws_private_subnet_with_nat("vpc-1", "eu-north-1", "acme") == "subnet-b"


def test_private_subnet_none_found(mocker):
    from climorc.aws.query import get_aws_private_subnet_with_nat

    mocker.patch(
        "climorc.aws.query.subprocess.run",
        return_value=make_subprocess_result(stdout="\n"),
    )
    assert get_aws_private_subnet_with_nat("vpc-1", "eu-north-1", "acme") is None
