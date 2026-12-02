"""Tests for climorc.gcp.ws CLI commands — all workstation commands."""

import base64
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
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_create_workstation_instance")

    result = runner.invoke(app, ["gcp", "ws", "launch", "test-ws"])
    assert result.exit_code == 0
    assert "created successfully" in result.output


def test_launch_uses_dedicated_workstation_service_account(mocker):
    """WS launches as the least-privilege workstation SA derived from the project."""
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mock_create = mocker.patch("climorc.gcp.ws.gcp_create_workstation_instance")

    result = runner.invoke(app, ["gcp", "ws", "launch", "test-ws"])
    assert result.exit_code == 0
    # 4th positional arg is the service account passed to gcloud.
    service_account = mock_create.call_args.args[3]
    assert service_account == "cesm-analysis-ws-euw4b@test-project.iam.gserviceaccount.com"
    # Never the broad default compute service account.
    assert "developer.gserviceaccount.com" not in service_account


def test_launch_uses_zone_specific_service_account(mocker):
    """A usc1 workstation launches as its own SA, not euw4b's (zone-keyed)."""
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mock_create = mocker.patch("climorc.gcp.ws.gcp_create_workstation_instance")

    result = runner.invoke(app, ["gcp", "ws", "launch", "test-ws", "--zone", "us-central1-b"])
    assert result.exit_code == 0
    service_account = mock_create.call_args.args[3]
    assert service_account == "cesm-analysis-ws-usc1b@test-project.iam.gserviceaccount.com"


def test_launch_error(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch(
        "climorc.gcp.ws.gcp_create_workstation_instance",
        side_effect=ClimorcError("quota exceeded"),
    )

    result = runner.invoke(app, ["gcp", "ws", "launch", "test-ws"])
    assert result.exit_code == 1
    assert "Error creating workstation" in result.output


# --- list ---


def test_list_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.ws.gcp_list_workstation_instances",
        return_value="test-ws   europe-west4-b   RUNNING   e2-standard-4   35.1.2.3\n",
    )

    result = runner.invoke(app, ["gcp", "ws", "list"])
    assert result.exit_code == 0
    assert "test-ws" in result.output


def test_list_empty(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.gcp_list_workstation_instances", return_value="")

    result = runner.invoke(app, ["gcp", "ws", "list"])
    assert result.exit_code == 0
    assert "No workstations found" in result.output


# --- ssh ---


def test_ssh_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_ssh_to_instance")

    result = runner.invoke(app, ["gcp", "ws", "ssh", "test-ws"])
    assert result.exit_code == 0
    assert "Connecting" in result.output


def test_ssh_runs_a_remote_command(mocker):
    """A workstation must be scriptable, as `cesm ssh <cmd>` already is."""
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    interactive = mocker.patch("climorc.gcp.ws.gcp_ssh_to_instance")
    iap = mocker.patch("climorc.gcp.ws.gcp_iap_ssh", return_value=0)

    result = runner.invoke(app, ["gcp", "ws", "ssh", "test-ws", "--", "df", "-h"])
    assert result.exit_code == 0, result.output
    interactive.assert_not_called()
    # Space-joined for the remote shell, and targeted as user@name.
    assert iap.call_args.args[0] == "ubuntu@test-ws"
    assert iap.call_args.args[3] == "df -h"


def test_ssh_remote_command_propagates_exit_code(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_iap_ssh", return_value=42)

    result = runner.invoke(app, ["gcp", "ws", "ssh", "test-ws", "false"])
    assert result.exit_code == 42


def test_ssh_error(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch(
        "climorc.gcp.ws.gcp_ssh_to_instance",
        side_effect=ClimorcError("connection refused"),
    )

    result = runner.invoke(app, ["gcp", "ws", "ssh", "test-ws"])
    assert result.exit_code == 1
    assert "Error connecting" in result.output


# --- start ---


def test_start_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_start_instance")

    result = runner.invoke(app, ["gcp", "ws", "start", "test-ws"])
    assert result.exit_code == 0
    assert "started successfully" in result.output


def test_start_error(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch(
        "climorc.gcp.ws.gcp_start_instance",
        side_effect=ClimorcError("instance not found"),
    )

    result = runner.invoke(app, ["gcp", "ws", "start", "test-ws"])
    assert result.exit_code == 1
    assert "Error starting workstation" in result.output


# --- start --instance-type ---


def test_start_with_instance_type_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_get_instance_status", return_value="TERMINATED")
    mocker.patch("climorc.gcp.ws.gcp_set_machine_type")
    mocker.patch("climorc.gcp.ws.gcp_start_instance")

    result = runner.invoke(app, ["gcp", "ws", "start", "test-ws", "--instance-type", "n2-standard-8"])
    assert result.exit_code == 0
    assert "Machine type changed to n2-standard-8" in result.output
    assert "started successfully" in result.output


def test_start_with_instance_type_short_flag(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_get_instance_status", return_value="TERMINATED")
    mocker.patch("climorc.gcp.ws.gcp_set_machine_type")
    mocker.patch("climorc.gcp.ws.gcp_start_instance")

    result = runner.invoke(app, ["gcp", "ws", "start", "test-ws", "-t", "e2-standard-4"])
    assert result.exit_code == 0
    assert "Machine type changed to e2-standard-4" in result.output


def test_start_with_instance_type_not_stopped(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_get_instance_status", return_value="RUNNING")

    result = runner.invoke(app, ["gcp", "ws", "start", "test-ws", "-t", "n2-standard-8"])
    assert result.exit_code == 1
    assert "must be stopped" in result.output


# --- stop ---


def test_stop_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_stop_instance")

    result = runner.invoke(app, ["gcp", "ws", "stop", "test-ws"])
    assert result.exit_code == 0
    assert "stopped successfully" in result.output


def test_stop_error(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch(
        "climorc.gcp.ws.gcp_stop_instance",
        side_effect=ClimorcError("instance not found"),
    )

    result = runner.invoke(app, ["gcp", "ws", "stop", "test-ws"])
    assert result.exit_code == 1
    assert "Error stopping workstation" in result.output


# --- destroy ---


def test_destroy_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_delete_instance")

    # Provide the machine name as confirmation input
    result = runner.invoke(app, ["gcp", "ws", "destroy", "test-ws"], input="test-ws\n")
    assert result.exit_code == 0
    assert "destroyed successfully" in result.output


def test_destroy_yes_skips_the_prompt(mocker):
    """Unattended teardown: without --yes a workstation could only be destroyed by
    hand, which is why the e2e had to pipe the machine name into stdin."""
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    delete = mocker.patch("climorc.gcp.ws.gcp_delete_instance")

    result = runner.invoke(app, ["gcp", "ws", "destroy", "test-ws", "--yes"])
    assert result.exit_code == 0, result.output
    assert "destroyed successfully" in result.output
    assert "type the machine name" not in result.output
    delete.assert_called_once()


def test_destroy_wrong_name(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    result = runner.invoke(app, ["gcp", "ws", "destroy", "test-ws"], input="wrong-name\n")
    assert result.exit_code == 1
    assert "does not match" in result.output


# --- code ---


def test_code_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_refresh_ssh_key")
    mocker.patch("climorc.gcp.ws.gcp_get_instance_internal_ip", return_value="10.0.0.1")
    mocker.patch("climorc.gcp.ws.gcp_ensure_iap_ssh_config")
    mocker.patch("climorc.gcp.ws.gcp_verify_ssh_connection")
    mocker.patch("climorc.gcp.ws.gcp_open_vscode_remote")

    result = runner.invoke(app, ["gcp", "ws", "code", "test-ws"])
    assert result.exit_code == 0
    assert "VS Code" in result.output or "Launching" in result.output


# --- download ---


def test_download_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_scp_download")

    result = runner.invoke(app, ["gcp", "ws", "download", "/remote/file.nc"])
    assert result.exit_code == 0
    assert "Downloaded successfully" in result.output


def test_download_error(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch(
        "climorc.gcp.ws.gcp_scp_download",
        side_effect=ClimorcError("SCP failed"),
    )

    result = runner.invoke(app, ["gcp", "ws", "download", "/remote/file.nc"])
    assert result.exit_code == 1
    assert "Error downloading" in result.output


# --- upload ---


def test_upload_success(mocker, tmp_path):
    local_file = tmp_path / "data.nc"
    local_file.write_text("data")

    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch("climorc.gcp.ws.gcp_ssh_command")
    mocker.patch("climorc.gcp.ws.gcp_scp_upload")

    result = runner.invoke(app, ["gcp", "ws", "upload", str(local_file)])
    assert result.exit_code == 0
    assert "Uploaded successfully" in result.output


def test_upload_file_not_found(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    result = runner.invoke(app, ["gcp", "ws", "upload", "/nonexistent/file.nc"])
    assert result.exit_code == 1
    assert "does not exist" in result.output


# --- launch bucket mounting ---


def test_launch_default_bucket(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    captured_script = {}

    def capture_startup_script(*args, **kwargs):
        with open(args[4]) as f:
            captured_script["content"] = f.read()

    mocker.patch("climorc.gcp.ws.gcp_create_workstation_instance", side_effect=capture_startup_script)

    result = runner.invoke(app, ["gcp", "ws", "launch", "test-ws"])
    assert result.exit_code == 0
    # Workstation mounts the hardcoded default bucket (GCP US prod) at ~/model-data.
    script = captured_script["content"]
    assert "myorg-model-data-usc1" in script
    assert "/home/ubuntu/model-data " in script


def test_launch_does_not_mount_dev_buckets(mocker):
    """Launch mounts only the single default bucket; extra/dev buckets are mounted
    on demand via `ws mount`, not baked into the launch script."""
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    captured_script = {}

    def capture_startup_script(*args, **kwargs):
        with open(args[4]) as f:
            captured_script["content"] = f.read()

    mocker.patch("climorc.gcp.ws.gcp_create_workstation_instance", side_effect=capture_startup_script)

    result = runner.invoke(app, ["gcp", "ws", "launch", "test-ws"])
    assert result.exit_code == 0
    script = captured_script["content"]
    assert "myorg-model-data-euw4-dev" not in script
    assert "myorg-model-data-usc1-dev" not in script
    # Only one gcsfuse mount is present (the default bucket).
    assert script.count("gcsfuse --implicit-dirs") == 1


def test_launch_mount_is_resilient_to_missing_bucket(mocker):
    """A missing/inaccessible bucket must not abort the startup script: each mount
    runs inside an `if` (so `set -e` doesn't trip), fstab is only written on a
    successful mount, and failures are logged and skipped."""
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    captured_script = {}

    def capture_startup_script(*args, **kwargs):
        with open(args[4]) as f:
            captured_script["content"] = f.read()

    mocker.patch("climorc.gcp.ws.gcp_create_workstation_instance", side_effect=capture_startup_script)

    result = runner.invoke(app, ["gcp", "ws", "launch", "test-ws"])
    assert result.exit_code == 0
    script = captured_script["content"]
    # Mount is guarded so one dead bucket can't abort the whole script.
    assert "if gcsfuse --implicit-dirs" in script
    # fstab entry lives inside the success branch (only written when mount succeeds).
    assert "/etc/fstab" in script
    # Failures are surfaced and skipped, not fatal.
    assert "missing or inaccessible" in script


# --- mount / unmount / list-buckets ---


def test_mount_bucket_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    captured = {}

    def fake_ssh(user, machine, command, zone, project_id):
        captured["command"] = command
        captured["machine"] = machine
        return SimpleNamespace(returncode=0, stdout="Mounted", stderr="")

    mocker.patch("climorc.gcp.ws.gcp_ssh_command_result", side_effect=fake_ssh)

    result = runner.invoke(app, ["gcp", "ws", "mount", "myorg-model-data-euw4"])
    assert result.exit_code == 0
    assert captured["machine"] == "testuser-ws"
    script = _decode_remote_script(captured["command"])
    # Required mount → fatal on failure, mounts via gcsfuse, persists in fstab.
    assert "gcsfuse --implicit-dirs" in script
    assert "myorg-model-data-euw4" in script
    assert "exit 1" in script
    assert "/etc/fstab" in script


def test_mount_bucket_failure_exits_nonzero(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")
    mocker.patch(
        "climorc.gcp.ws.gcp_ssh_command_result",
        return_value=SimpleNamespace(returncode=1, stdout="", stderr="bucket not found"),
    )

    result = runner.invoke(app, ["gcp", "ws", "mount", "nope-bucket"])
    assert result.exit_code == 1


def test_mount_bucket_custom_dir(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    captured = {}
    mocker.patch(
        "climorc.gcp.ws.gcp_ssh_command_result",
        side_effect=lambda *a, **k: (
            captured.update(command=a[2]) or SimpleNamespace(returncode=0, stdout="", stderr="")
        ),
    )

    result = runner.invoke(app, ["gcp", "ws", "mount", "some-bucket", "--dir", "analysis"])
    assert result.exit_code == 0
    assert "/home/ubuntu/analysis" in _decode_remote_script(captured["command"])


def test_unmount_bucket_success(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.ws.get_current_user", return_value="testuser")

    captured = {}
    mocker.patch(
        "climorc.gcp.ws.gcp_ssh_command_result",
        side_effect=lambda *a, **k: (
            captured.update(command=a[2]) or SimpleNamespace(returncode=0, stdout="", stderr="")
        ),
    )

    result = runner.invoke(app, ["gcp", "ws", "unmount", "some-bucket"])
    assert result.exit_code == 0
    script = _decode_remote_script(captured["command"])
    assert "fusermount -u /home/ubuntu/some-bucket" in script
    assert "grep -v ' /home/ubuntu/some-bucket ' /etc/fstab" in script


def test_list_buckets(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    result = runner.invoke(app, ["gcp", "ws", "list-buckets"])
    assert result.exit_code == 0
    # Default (US prod) is listed and marked; dev buckets are discoverable too.
    assert "myorg-model-data-usc1" in result.output
    assert "euw4-dev" in result.output


# --- ssh --controller ---


def test_ssh_controller(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.ws.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.ws.gcp_iap_ssh")

    result = runner.invoke(app, ["gcp", "ws", "ssh", "--controller"])
    assert result.exit_code == 0
    assert "controller" in result.output.lower()


def test_ssh_controller_with_cluster_flag(mocker):
    """--controller --cluster eu should look up the EU cluster name."""
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mock_find = mocker.patch(
        "climorc.gcp.ws.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.ws.gcp_iap_ssh")

    result = runner.invoke(app, ["gcp", "ws", "ssh", "--controller", "--cluster", "euw4"])
    assert result.exit_code == 0
    mock_find.assert_called_once_with("cesm-euw4b", "test-project")


# --- code --controller ---


def test_code_controller(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.ws.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.ws.gcp_refresh_ssh_key")
    mocker.patch("climorc.gcp.ws.gcp_get_instance_internal_ip", return_value="10.0.0.2")
    mocker.patch("climorc.gcp.ws.gcp_ensure_iap_ssh_config")
    mocker.patch("climorc.gcp.ws.gcp_verify_ssh_connection")
    mocker.patch("climorc.gcp.ws.gcp_open_vscode_remote")

    result = runner.invoke(app, ["gcp", "ws", "code", "--controller"])
    assert result.exit_code == 0
    assert "IAP tunnel" in result.output


# --- download --controller ---


def test_download_controller(mocker):
    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.ws.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.ws.gcp_iap_scp_download")

    result = runner.invoke(app, ["gcp", "ws", "download", "/remote/file.nc", "--controller"])
    assert result.exit_code == 0
    assert "Downloaded successfully" in result.output


# --- upload --controller ---


def test_upload_controller(mocker, tmp_path):
    local_file = tmp_path / "data.nc"
    local_file.write_text("data")

    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.ws.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.ws.gcp_iap_ssh_command")
    mocker.patch("climorc.gcp.ws.gcp_iap_scp_upload")

    result = runner.invoke(app, ["gcp", "ws", "upload", str(local_file), "--controller"])
    assert result.exit_code == 0
    assert "Uploaded successfully" in result.output


def test_upload_dir_strips_trailing_slash(mocker, tmp_path):
    """Uploading a directory should strip trailing slash so scp copies the dir itself."""
    local_dir = tmp_path / "my_data"
    local_dir.mkdir()
    (local_dir / "file.txt").write_text("content")

    mocker.patch("climorc.gcp.ws.check_gcp_authentication")
    mocker.patch("climorc.gcp.ws.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.ws.gcp_find_cluster_controller",
        return_value=("controller-1", "europe-west4-b"),
    )
    mocker.patch("climorc.gcp.ws.gcp_iap_ssh_command")
    mock_scp = mocker.patch("climorc.gcp.ws.gcp_iap_scp_upload")

    # Pass path WITH trailing slash
    result = runner.invoke(app, ["gcp", "ws", "upload", str(local_dir) + "/", "/tmp/", "--controller"])
    assert result.exit_code == 0
    # The source passed to scp should NOT have a trailing slash
    source_arg = mock_scp.call_args[0][0]
    assert not source_arg.endswith("/")
    assert source_arg.endswith("my_data")
