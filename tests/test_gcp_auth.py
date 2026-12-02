"""Tests for climorc.gcp.auth — GCP login command."""

import subprocess

from typer.testing import CliRunner

from climorc.app import app
from tests.conftest import make_subprocess_result

runner = CliRunner()


# --- gcp_login ---


def test_gcp_login_success(mocker):
    mocker.patch("climorc.gcp.auth.subprocess.run")
    from climorc.gcp.auth import gcp_login

    gcp_login()


def test_gcp_login_failure(mocker):
    from click.exceptions import Exit

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "gcloud"),
    )

    import pytest

    from climorc.gcp.auth import gcp_login

    with pytest.raises(Exit):
        gcp_login()


def test_gcp_login_gcloud_not_found(mocker):
    from click.exceptions import Exit

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        side_effect=FileNotFoundError("gcloud not found"),
    )

    import pytest

    from climorc.gcp.auth import gcp_login

    with pytest.raises(Exit):
        gcp_login()


# --- CLI invocation ---


def test_login_command(mocker):
    mocker.patch("climorc.gcp.auth.subprocess.run")
    result = runner.invoke(app, ["gcp", "login"])
    assert result.exit_code == 0
    assert "authenticated" in result.output.lower() or "Successfully" in result.output


# --- check_gcp_authentication (service-account / headless workstation path) ---


def test_check_gcp_authentication_passes_with_active_credentials(mocker):
    """A workstation SA that can read project + list instances authenticates silently."""
    from climorc.gcp.auth import check_gcp_authentication

    mock_run = mocker.patch("climorc.gcp.auth.subprocess.run")
    mock_run.side_effect = [
        make_subprocess_result(stdout="my-project\n"),  # config get-value project
        make_subprocess_result(stdout="controller\n"),  # compute instances list
    ]
    check_gcp_authentication()  # must not raise or prompt


def test_check_gcp_authentication_no_tty_exits_without_prompt(mocker):
    """Headless (no TTY): fail fast instead of hanging on an interactive confirm."""
    import pytest
    from click.exceptions import Exit

    from climorc.gcp.auth import check_gcp_authentication

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="", returncode=1),
    )
    mocker.patch("climorc.gcp.auth.sys.stdin.isatty", return_value=False)
    confirm = mocker.patch("climorc.gcp.auth.typer.confirm")

    with pytest.raises(Exit):
        check_gcp_authentication()
    confirm.assert_not_called()


# --- ADC: a SEPARATE credential from the gcloud CLI login (#248) ---


def test_gcp_login_authenticates_both_cli_and_adc(mocker):
    """Packer/Terraform use ADC, so a login that skips it leaves them broken."""
    from climorc.gcp.auth import gcp_login

    run = mocker.patch("climorc.gcp.auth.subprocess.run", return_value=make_subprocess_result(returncode=0))
    gcp_login()

    called = [c.args[0] for c in run.call_args_list]
    assert ["gcloud", "auth", "login"] in called
    assert ["gcloud", "auth", "application-default", "login"] in called


def test_adc_is_valid_true_on_zero_exit(mocker):
    from climorc.gcp.auth import adc_is_valid

    mocker.patch(
        "climorc.gcp.auth.subprocess.run", return_value=make_subprocess_result(stdout="ya29.REDACTED", returncode=0)
    )
    assert adc_is_valid() is True


def test_adc_is_valid_false_on_expired(mocker):
    """`invalid_rapt` reauth failures exit non-zero — that is the whole signal."""
    from climorc.gcp.auth import adc_is_valid

    mocker.patch("climorc.gcp.auth.subprocess.run", return_value=make_subprocess_result(returncode=1))
    assert adc_is_valid() is False


def test_adc_is_valid_false_without_gcloud(mocker):
    from climorc.gcp.auth import adc_is_valid

    mocker.patch("climorc.gcp.auth.subprocess.run", side_effect=FileNotFoundError)
    assert adc_is_valid() is False


def test_adc_check_never_returns_token_material(mocker):
    """Per #242 the probe uses the exit status only; the token must not escape."""
    from climorc.gcp.auth import adc_is_valid

    mocker.patch(
        "climorc.gcp.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="ya29.a-real-looking-token", returncode=0),
    )
    result = adc_is_valid()
    assert result is True
    assert not isinstance(result, str)


def test_project_id_prefers_the_configured_project(mocker):
    """gcloud's active project may be anything; a configured one must win over it."""
    from climorc import config
    from climorc.gcp.auth import get_gcp_project_id

    mocker.patch.object(config.settings.gcp, "project", "configured-project")
    run = mocker.patch("subprocess.run", return_value=make_subprocess_result(stdout="ambient-project\n"))
    assert get_gcp_project_id() == "configured-project"
    run.assert_not_called()


def test_project_id_falls_back_to_gcloud(mocker):
    from climorc import config
    from climorc.gcp.auth import get_gcp_project_id

    mocker.patch.object(config.settings.gcp, "project", "")
    mocker.patch("subprocess.run", return_value=make_subprocess_result(stdout="ambient-project\n"))
    assert get_gcp_project_id() == "ambient-project"
