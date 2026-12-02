"""Tests for climorc.aws.images CLI commands."""

from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()


# --- list ---


def test_list_images(mocker):
    mocker.patch("climorc.aws.images.check_aws_authentication")
    mocker.patch(
        "climorc.aws.images.list_cesm_amis",
        return_value="ami-123  cesm-parallelcluster-v1  2024-01-15  available\n",
    )
    result = runner.invoke(app, ["aws", "image", "list"])
    assert result.exit_code == 0
    assert "ami-123" in result.output


def test_list_images_empty(mocker):
    mocker.patch("climorc.aws.images.check_aws_authentication")
    mocker.patch(
        "climorc.aws.images.list_cesm_amis",
        return_value="",
    )
    result = runner.invoke(app, ["aws", "image", "list"])
    assert result.exit_code == 0
    assert "No CESM AMIs found" in result.output


def test_list_images_auth_failure(mocker):
    mocker.patch(
        "climorc.aws.images.check_aws_authentication",
        side_effect=SystemExit(1),
    )
    result = runner.invoke(app, ["aws", "image", "list"])
    assert result.exit_code != 0


# --- build ---


def test_build_image(mocker):
    mocker.patch("climorc.aws.images.check_aws_authentication")
    run_mock = mocker.patch("climorc.aws.images.run")
    result = runner.invoke(app, ["aws", "image", "build"])
    assert result.exit_code == 0, result.output
    cmds = [c.args[0] for c in run_mock.call_args_list]
    assert cmds[0] == ["packer", "init", "cesm-slurm.pkr.hcl"]
    assert cmds[1][:2] == ["packer", "build"]
    assert "aws_region=eu-north-1" in cmds[1]  # default region
    assert cmds[1][-1] == "cesm-slurm.pkr.hcl"
    assert str(run_mock.call_args_list[1].kwargs["cwd"]).endswith("aws/bakery/cesm-hpc")


def test_build_image_profile_sets_aws_profile_env(mocker):
    mocker.patch("climorc.aws.images.check_aws_authentication")
    run_mock = mocker.patch("climorc.aws.images.run")
    result = runner.invoke(app, ["aws", "image", "build", "--profile", "acme"])
    assert result.exit_code == 0, result.output
    assert run_mock.call_args_list[1].kwargs["env"]["AWS_PROFILE"] == "acme"


def test_build_image_no_profile_omits_env(mocker, monkeypatch):
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    mocker.patch("climorc.aws.images.check_aws_authentication")
    run_mock = mocker.patch("climorc.aws.images.run")
    result = runner.invoke(app, ["aws", "image", "build", "--profile", ""])
    assert result.exit_code == 0, result.output
    assert "AWS_PROFILE" not in run_mock.call_args_list[1].kwargs["env"]


def test_build_image_failure(mocker):
    from climorc.exceptions import ClimorcError

    mocker.patch("climorc.aws.images.check_aws_authentication")
    mocker.patch("climorc.aws.images.run", side_effect=ClimorcError("packer boom"))
    result = runner.invoke(app, ["aws", "image", "build"])
    assert result.exit_code == 1
    assert "Image build failed" in result.output
