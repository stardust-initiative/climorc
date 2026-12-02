"""Tests for climorc.aws.auth — AWS SSO login command + credential check."""

import subprocess

import pytest
from click.exceptions import Exit
from typer.testing import CliRunner

from climorc.app import app
from tests.conftest import make_subprocess_result

runner = CliRunner()


# --- aws_login ---


def test_aws_login_success(mocker):
    run = mocker.patch("climorc.aws.auth.subprocess.run")
    mocker.patch("climorc.aws.auth.aws_identity", return_value=None)
    from climorc.aws.auth import aws_login

    aws_login()
    run.assert_called_once_with(["aws", "sso", "login"], check=True)


def test_aws_login_with_profile_passes_flag(mocker):
    run = mocker.patch("climorc.aws.auth.subprocess.run")
    mocker.patch("climorc.aws.auth.aws_identity", return_value=None)
    from climorc.aws.auth import aws_login

    aws_login("my-sso")
    run.assert_called_once_with(["aws", "sso", "login", "--profile", "my-sso"], check=True)


def test_aws_login_is_a_noop_when_credentials_already_work(mocker):
    """SSO is one way to hold credentials, not the only one — static keys, env
    vars and an instance role are equally valid and cannot be "logged in" to.
    Going straight to `aws sso login` failed on a perfectly good non-SSO profile."""
    run = mocker.patch("climorc.aws.auth.subprocess.run")
    mocker.patch("climorc.aws.auth.aws_identity", return_value="arn:aws:iam::1:user/x")
    from climorc.aws.auth import aws_login

    aws_login("static-keys-profile")
    run.assert_not_called()


def test_aws_login_force_reruns_sso_even_when_authenticated(mocker):
    run = mocker.patch("climorc.aws.auth.subprocess.run")
    mocker.patch("climorc.aws.auth.aws_identity", return_value="arn:aws:iam::1:user/x")
    from climorc.aws.auth import aws_login

    aws_login("my-sso", force=True)
    run.assert_called_once_with(["aws", "sso", "login", "--profile", "my-sso"], check=True)


def test_aws_identity_returns_none_when_credentials_fail(mocker):
    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=subprocess.CompletedProcess([], 255, stdout="", stderr="err"),
    )
    from climorc.aws.auth import aws_identity

    assert aws_identity("nope") is None


def test_aws_login_failure(mocker):
    mocker.patch("climorc.aws.auth.aws_identity", return_value=None)
    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, "aws"),
    )
    from climorc.aws.auth import aws_login

    with pytest.raises(Exit):
        aws_login()


def test_aws_login_aws_cli_not_found(mocker):
    mocker.patch("climorc.aws.auth.aws_identity", return_value=None)
    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        side_effect=FileNotFoundError("aws not found"),
    )
    from climorc.aws.auth import aws_login

    with pytest.raises(Exit):
        aws_login()


# --- CLI invocation ---


def test_login_command(mocker):
    mocker.patch("climorc.aws.auth.subprocess.run")
    result = runner.invoke(app, ["aws", "login"])
    assert result.exit_code == 0
    assert "authenticated" in result.output.lower() or "Successfully" in result.output


# --- check_aws_authentication (workstation / headless path) ---


def test_check_aws_authentication_passes_with_active_credentials(mocker):
    """A workstation IAM role that resolves get-caller-identity authenticates silently."""
    from climorc.aws.auth import check_aws_authentication

    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="arn:aws:iam::1:role/ws\n"),
    )
    check_aws_authentication()  # must not raise or prompt


def test_check_aws_authentication_default_chain_omits_profile(mocker):
    """Empty profile must not leak an AWS_PROFILE into the child env."""
    import os

    from climorc.aws.auth import check_aws_authentication

    run = mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="arn\n"),
    )
    mocker.patch.dict(os.environ, {"AWS_PROFILE": "leftover"}, clear=False)
    check_aws_authentication()
    assert "AWS_PROFILE" not in run.call_args.kwargs["env"]


def test_check_aws_authentication_profile_sets_env(mocker):
    from climorc.aws.auth import check_aws_authentication

    run = mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="arn\n"),
    )
    check_aws_authentication("my-sso")
    assert run.call_args.kwargs["env"]["AWS_PROFILE"] == "my-sso"


def test_check_aws_authentication_no_tty_exits_without_prompt(mocker):
    """Headless (no TTY): fail fast instead of hanging on an interactive confirm."""
    from climorc.aws.auth import check_aws_authentication

    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        return_value=make_subprocess_result(stdout="", returncode=1),
    )
    mocker.patch("climorc.aws.auth.sys.stdin.isatty", return_value=False)
    confirm = mocker.patch("climorc.aws.auth.typer.confirm")

    with pytest.raises(Exit):
        check_aws_authentication()
    confirm.assert_not_called()


def test_check_aws_authentication_tty_offers_login(mocker):
    """On a TTY, a failed check offers interactive SSO login."""
    from climorc.aws.auth import check_aws_authentication

    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        side_effect=[
            make_subprocess_result(stdout="", returncode=1),  # get-caller-identity fails
            make_subprocess_result(stdout=""),  # aws sso login succeeds
        ],
    )
    # aws_login re-checks the identity before falling back to SSO; stub it out so
    # this stays a test of the offer, not of the credential probe.
    mocker.patch("climorc.aws.auth.aws_identity", return_value=None)
    mocker.patch("climorc.aws.auth.sys.stdin.isatty", return_value=True)
    confirm = mocker.patch("climorc.aws.auth.typer.confirm", return_value=True)

    check_aws_authentication()  # must not raise — login accepted
    confirm.assert_called_once()


def test_check_aws_authentication_aws_cli_not_found(mocker):
    from climorc.aws.auth import check_aws_authentication

    mocker.patch(
        "climorc.aws.auth.subprocess.run",
        side_effect=FileNotFoundError("aws not found"),
    )
    with pytest.raises(Exit):
        check_aws_authentication()
