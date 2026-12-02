"""Tests for climorc.gcp.invoke_gcp_cli — climorc-specific GCP CLI invocations."""

from tests.conftest import make_subprocess_result

# --- gcp_create_workstation_instance ---


def test_gcp_create_workstation_instance_calls_correct_command(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_create_workstation_instance

    mock_run = mocker.patch("climorc.gcp.invoke_gcp_cli.subprocess.run")
    gcp_create_workstation_instance(
        "test-ws", "us-central1-a", "n2-standard-32", "sa@dev.iam", "/tmp/startup.sh", "test-project"
    )
    mock_run.assert_called_once()
    args = mock_run.call_args
    assert args[0][0][0] == "gcloud"
    assert "test-ws" in args[0][0]
    assert "--no-address" in args[0][0]
    assert args[1]["check"] is True


# --- gcp_list_workstation_instances ---


def test_gcp_list_workstation_instances_returns_stdout(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_workstation_instances

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="table output\n"),
    )
    assert gcp_list_workstation_instances("test-project") == "table output\n"


# --- gcp_start_instance ---


def test_gcp_start_instance_calls_correct_command(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_start_instance

    mock_run = mocker.patch("climorc.gcp.invoke_gcp_cli.subprocess.run")
    gcp_start_instance("test-ws", "us-central1-a", "test-project")
    mock_run.assert_called_once()
    cmd = mock_run.call_args[0][0]
    assert cmd[:4] == ["gcloud", "compute", "instances", "start"]
    assert "test-ws" in cmd


# --- gcp_stop_instance ---


def test_gcp_stop_instance_calls_correct_command(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_stop_instance

    mock_run = mocker.patch("climorc.gcp.invoke_gcp_cli.subprocess.run")
    gcp_stop_instance("test-ws", "us-central1-a", "test-project")
    mock_run.assert_called_once()
    cmd = mock_run.call_args[0][0]
    assert cmd[:4] == ["gcloud", "compute", "instances", "stop"]
    assert "test-ws" in cmd


# --- gcp_delete_instance ---


def test_gcp_delete_instance_calls_correct_command(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_delete_instance

    mock_run = mocker.patch("climorc.gcp.invoke_gcp_cli.subprocess.run")
    gcp_delete_instance("test-ws", "us-central1-a", "test-project")
    mock_run.assert_called_once()
    cmd = mock_run.call_args[0][0]
    assert cmd[:4] == ["gcloud", "compute", "instances", "delete"]
    assert "test-ws" in cmd
    assert "--quiet" in cmd


# --- gcp_get_instance_status ---


def test_gcp_get_instance_status_returns_status(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_get_instance_status

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="TERMINATED\n"),
    )
    assert gcp_get_instance_status("test-ws", "us-central1-a", "test-project") == "TERMINATED"


def test_gcp_get_instance_status_raises_on_error(mocker):
    import subprocess

    import pytest

    from climorc.exceptions import ClimorcError
    from climorc.gcp.invoke_gcp_cli import gcp_get_instance_status

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises(ClimorcError, match="Failed to get status"):
        gcp_get_instance_status("test-ws", "us-central1-a", "test-project")


# --- gcp_set_machine_type ---


def test_gcp_set_machine_type_calls_correct_command(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_set_machine_type

    mock_run = mocker.patch("climorc.gcp.invoke_gcp_cli.subprocess.run")
    gcp_set_machine_type("test-ws", "us-central1-a", "n2-standard-8", "test-project")
    mock_run.assert_called_once()
    cmd = mock_run.call_args[0][0]
    assert cmd[:4] == ["gcloud", "compute", "instances", "set-machine-type"]
    assert "test-ws" in cmd
    assert "--machine-type=n2-standard-8" in cmd


def test_gcp_set_machine_type_raises_on_error(mocker):
    import subprocess

    import pytest

    from climorc.exceptions import ClimorcError
    from climorc.gcp.invoke_gcp_cli import gcp_set_machine_type

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises(ClimorcError, match="Failed to set machine type"):
        gcp_set_machine_type("test-ws", "us-central1-a", "n2-standard-8", "test-project")


# --- gcp_list_cluster_instances ---


def test_gcp_list_cluster_instances_returns_stdout(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_cluster_instances

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="cluster instances\n"),
    )
    assert gcp_list_cluster_instances("cesm-cluster", "test-project") == "cluster instances\n"


def test_gcp_list_cluster_instances_returns_empty_on_error(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_cluster_instances

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(returncode=1),
    )
    assert gcp_list_cluster_instances("cesm-cluster", "test-project") == ""


# --- gcp_find_cluster_controller ---


def test_gcp_find_cluster_controller_found(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_find_cluster_controller

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="cesmeuw4b-controller\teurope-west4-b\n"),
    )
    result = gcp_find_cluster_controller("cesm-euw4b", "test-project")
    assert result == ("cesmeuw4b-controller", "europe-west4-b")


def test_gcp_find_cluster_controller_not_found(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_find_cluster_controller

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout=""),
    )
    assert gcp_find_cluster_controller("cesm-euw4b", "test-project") is None


# --- gcp_list_lustre_instances ---


def test_gcp_list_lustre_instances_returns_stdout(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_lustre_instances

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="lustre info\n"),
    )
    assert gcp_list_lustre_instances("europe-west4-b", "test-project") == "lustre info\n"


def test_gcp_list_lustre_instances_returns_empty_on_error(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_lustre_instances

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(returncode=1),
    )
    assert gcp_list_lustre_instances("europe-west4-b", "test-project") == ""


# --- gcp_list_images ---


def test_gcp_list_images_returns_stdout(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_images

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="image table\n"),
    )
    assert gcp_list_images("test-project", "cesm-slurm", 10) == "image table\n"


def test_gcp_list_lustre_instances_scopes_to_the_cluster(mocker):
    """Listing by location alone returned every cluster's filesystem in the zone,
    so a dev cluster reported prod's Lustre as its own shared storage."""
    from climorc.gcp.invoke_gcp_cli import gcp_list_lustre_instances

    run = mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="lustre\n"),
    )
    gcp_list_lustre_instances("us-central1-b", "proj", "cesm-usc1b-dev")
    argv = run.call_args.args[0]
    assert "--filter=labels.ghpc_deployment=cesm-usc1b-dev" in argv


def test_gcp_list_lustre_instances_unscoped_without_a_deployment(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_lustre_instances

    run = mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="lustre\n"),
    )
    gcp_list_lustre_instances("us-central1-b", "proj")
    assert not any(a.startswith("--filter=") for a in run.call_args.args[0])


# --- gcp_list_slurm_base_images ---


def test_gcp_list_slurm_base_images_returns_stdout(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_slurm_base_images

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(stdout="base images\n"),
    )
    assert gcp_list_slurm_base_images() == ("base images\n", "")


def test_gcp_list_slurm_base_images_returns_empty_on_error(mocker):
    from climorc.gcp.invoke_gcp_cli import gcp_list_slurm_base_images

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(returncode=1, stderr="boom"),
    )
    assert gcp_list_slurm_base_images() == ("", "boom")


def test_gcp_list_slurm_base_images_surfaces_permission_warning(mocker):
    """gcloud exits 0 with an empty table when the caller lacks
    compute.images.list on the public project — the reason is only on stderr, so
    a return-code check alone turned a permission problem into a blank listing."""
    from climorc.gcp.invoke_gcp_cli import gcp_list_slurm_base_images

    mocker.patch(
        "climorc.gcp.invoke_gcp_cli.subprocess.run",
        return_value=make_subprocess_result(
            stdout="",
            returncode=0,
            stderr="WARNING: Some requests did not succeed.\n - Required 'compute.images.list' permission",
        ),
    )
    out, err = gcp_list_slurm_base_images()
    assert out == ""
    assert "compute.images.list" in err
