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
    assert "aws_region=xx-north-1" in cmds[1]  # default region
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


# --- copy ---


def _copy_mocks(mocker, newest="ami-src"):
    mocker.patch("climorc.aws.images.check_aws_authentication")
    mocker.patch("climorc.aws.images.newest_cesm_ami", return_value=newest)
    text = mocker.patch("climorc.aws.images._aws_text", side_effect=["cesm-parallelcluster-x", "ami-new"])
    run_mock = mocker.patch("climorc.aws.images.run", return_value=mocker.Mock(returncode=0))
    return text, run_mock


def test_copy_the_newest_ami_and_wait_for_it(mocker):
    text, run_mock = _copy_mocks(mocker)
    result = runner.invoke(app, ["aws", "image", "copy", "--to-region", "xx-west-1", "--region", "xx-north-1"])
    assert result.exit_code == 0, result.output
    copy_cmd = text.call_args_list[1].args[0]
    assert copy_cmd[:3] == ["aws", "ec2", "copy-image"]
    assert copy_cmd[copy_cmd.index("--source-image-id") + 1] == "ami-src"
    assert copy_cmd[copy_cmd.index("--name") + 1] == "cesm-parallelcluster-x"  # same name, so `add` finds it
    assert copy_cmd[copy_cmd.index("--region") + 1] == "xx-west-1"
    wait = run_mock.call_args.args[0]
    assert wait[:4] == ["aws", "ec2", "wait", "image-available"] and "ami-new" in wait


def test_copy_without_an_ami_says_how_to_build_one(mocker):
    text, _ = _copy_mocks(mocker, newest="")
    result = runner.invoke(app, ["aws", "image", "copy", "--to-region", "xx-west-1", "--region", "xx-north-1"])
    assert result.exit_code == 1
    assert "climorc aws image build --region xx-north-1" in " ".join(result.output.split())
    text.assert_not_called()
