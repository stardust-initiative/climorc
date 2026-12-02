"""Tests for private helpers in climorc.aws.ws."""

import base64

import pytest

# --- _resolve_machine_name ---


def test_resolve_machine_name_explicit():
    from climorc.aws.ws import _resolve_machine_name

    assert _resolve_machine_name("my-ws") == "my-ws"


def test_resolve_machine_name_default(mocker):
    from climorc.aws.ws import _resolve_machine_name

    mocker.patch("climorc.aws.ws.get_current_user", return_value="testuser")
    assert _resolve_machine_name(None) == "testuser-ws"


# --- _resolve_target ---


def test_resolve_target_headnode(mocker):
    from climorc.aws.ws import _resolve_target

    mocker.patch("climorc.aws.ws.get_parallelcluster_head_node_instance_id", return_value="i-head")
    target = _resolve_target(headnode=True, machine_name=None, cluster_name="mycluster", region="r", profile="p")
    assert target.target_type == "headnode"
    assert target.target_name == "mycluster"
    assert target.instance_id == "i-head"
    assert target.remote_path == "/shared/cesm"


def test_resolve_target_machine(mocker):
    from climorc.aws.ws import _resolve_target

    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value="i-ws")
    target = _resolve_target(headnode=False, machine_name="dev-ws", cluster_name="c", region="r", profile="p")
    assert target.target_type == "machine"
    assert target.target_name == "dev-ws"
    assert target.instance_id == "i-ws"
    assert target.user == "ubuntu"
    assert target.remote_path == "/home/ubuntu/model-data"


def test_resolve_target_default_name(mocker):
    from climorc.aws.ws import _resolve_target

    mocker.patch("climorc.aws.ws.get_current_user", return_value="alice")
    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value=None)
    target = _resolve_target(headnode=False, machine_name=None, cluster_name="c", region="r", profile="p")
    assert target.target_name == "alice-ws"


def test_resolve_target_headnode_not_found(mocker):
    from climorc.aws.ws import _resolve_target

    mocker.patch("climorc.aws.ws.get_parallelcluster_head_node_instance_id", return_value=None)
    target = _resolve_target(headnode=True, machine_name=None, cluster_name="c", region="r", profile="p")
    assert target.instance_id is None


def test_resolve_target_machine_not_found(mocker):
    from climorc.aws.ws import _resolve_target

    mocker.patch("climorc.aws.ws.get_aws_workstation_instance_id", return_value=None)
    target = _resolve_target(headnode=False, machine_name="ghost", cluster_name="c", region="r", profile="p")
    assert target.instance_id is None


def test_resolve_target_headnode_and_machine_conflict():
    from click.exceptions import Exit

    from climorc.aws.ws import _resolve_target

    with pytest.raises(Exit):
        _resolve_target(headnode=True, machine_name="ws", cluster_name="c", region="r", profile="p")


# --- _build_ws_user_data ---


def test_build_ws_user_data_contains_bucket():
    from climorc.aws.ws import _build_ws_user_data

    result = _build_ws_user_data("my-test-bucket")
    decoded = base64.b64decode(result).decode()
    assert "my-test-bucket" in decoded
    assert "s3fs my-test-bucket" in decoded


def test_build_ws_user_data_is_base64():
    from climorc.aws.ws import _build_ws_user_data

    result = _build_ws_user_data("some-bucket")
    decoded = base64.b64decode(result).decode()
    assert decoded.startswith("#!/bin/bash")


def test_build_ws_user_data_installs_ssm_plugin():
    """The ws needs the SSM session-manager-plugin for the `aws ssm start-session`
    ProxyCommand climorc uses to SSH to the cluster head node over SSM."""
    from climorc.aws.ws import _build_ws_user_data

    decoded = base64.b64decode(_build_ws_user_data("some-bucket")).decode()
    assert "session-manager-plugin.deb" in decoded
    assert "dpkg -i" in decoded


def test_build_ws_user_data_mount_is_resilient_to_missing_bucket():
    """A missing/inaccessible bucket must not abort user-data: the mount runs
    inside an `if` (so `set -e` doesn't trip), fstab is only written on a
    successful mount, and failure is logged and skipped."""
    from climorc.aws.ws import _build_ws_user_data

    decoded = base64.b64decode(_build_ws_user_data("my-test-bucket")).decode()
    # Mount is guarded so a dead bucket can't abort the rest of user-data.
    assert "if s3fs my-test-bucket" in decoded
    # fstab entry lives inside the success branch (only written when mount succeeds).
    assert "/etc/fstab" in decoded
    # Failure is surfaced and skipped, not fatal.
    assert "missing or inaccessible" in decoded
