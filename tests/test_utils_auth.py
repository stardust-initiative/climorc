"""Tests for authentication helpers with mocked subprocess."""

import subprocess

import click.exceptions
import pytest

from tests.conftest import make_subprocess_result

# --- check_aws_authentication ---


def test_check_aws_auth_success(mocker):
    from climorc.aws.auth import check_aws_authentication

    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=make_subprocess_result(stdout='{"Account": "123456"}'),
    )
    # Should not raise
    check_aws_authentication("acme")


def test_check_aws_auth_failure(mocker):
    from climorc.aws.auth import check_aws_authentication

    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=make_subprocess_result(returncode=1, stderr="auth error"),
    )
    with pytest.raises((SystemExit, click.exceptions.Exit)):
        check_aws_authentication("acme")


def test_check_aws_auth_cli_not_found(mocker):
    from climorc.aws.auth import check_aws_authentication

    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        side_effect=FileNotFoundError,
    )
    with pytest.raises((SystemExit, click.exceptions.Exit)):
        check_aws_authentication("acme")


def test_check_aws_auth_sets_profile_env(mocker):
    from climorc.aws.auth import check_aws_authentication

    mock_run = mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=make_subprocess_result(),
    )
    check_aws_authentication("my-profile")
    call_env = mock_run.call_args.kwargs.get("env") or mock_run.call_args[1].get("env")
    assert call_env["AWS_PROFILE"] == "my-profile"


# --- get_gcp_project_id ---


@pytest.fixture
def no_configured_project(monkeypatch):
    """The gcloud fallback only runs when neither the registry nor the env names one."""
    from climorc.config import settings

    monkeypatch.setattr(settings.gcp, "project", "")


def test_get_gcp_project_id_success(mocker, no_configured_project):
    from climorc.gcp.auth import get_gcp_project_id

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="my-project\n"),
    )
    assert get_gcp_project_id() == "my-project"


def test_get_gcp_project_id_empty(mocker, no_configured_project):
    from climorc.gcp.auth import get_gcp_project_id

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="\n"),
    )
    with pytest.raises((SystemExit, click.exceptions.Exit)):
        get_gcp_project_id()


def test_get_gcp_project_id_error(mocker, no_configured_project):
    from climorc.gcp.auth import get_gcp_project_id

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )
    with pytest.raises((SystemExit, click.exceptions.Exit)):
        get_gcp_project_id()


# --- check_gcp_authentication ---


def test_check_gcp_auth_success(mocker):
    from climorc.gcp.auth import check_gcp_authentication

    mock_run = mocker.patch("climorc.gcp.auth.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout="my-project\n"),  # project check
        make_subprocess_result(stdout="instance-1\n"),  # instances list
    ]
    check_gcp_authentication()


def test_check_gcp_auth_gcloud_not_found(mocker):
    from climorc.gcp.auth import check_gcp_authentication

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        side_effect=FileNotFoundError,
    )
    with pytest.raises((SystemExit, click.exceptions.Exit)):
        check_gcp_authentication()


# --- get_current_user ---


def test_get_current_user(mocker):
    from climorc.utils.auth import get_current_user

    mocker.patch("os.getlogin", return_value="testuser")
    assert get_current_user() == "testuser"
