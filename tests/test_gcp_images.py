"""Tests for climorc.gcp.images CLI commands."""

from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()


# --- list ---


def test_list_images(mocker):
    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="test-project")
    mocker.patch(
        "climorc.gcp.images.gcp_list_images",
        return_value="cesm-slurm-v1  cesm-slurm  READY  2024-01-15  200\n",
    )
    mocker.patch(
        "climorc.gcp.images.gcp_list_slurm_base_images",
        return_value=("slurm-hpc-rocky-v1  slurm-hpc-rocky  2024-01-10\n", ""),
    )
    result = runner.invoke(app, ["gcp", "image", "list"])
    assert result.exit_code == 0
    assert "cesm-slurm-v1" in result.output


def test_list_images_empty(mocker):
    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.images.gcp_list_images", return_value="")
    mocker.patch("climorc.gcp.images.gcp_list_slurm_base_images", return_value=("", ""))
    result = runner.invoke(app, ["gcp", "image", "list"])
    assert result.exit_code == 0
    assert "No images found" in result.output


def test_list_images_reports_why_base_images_are_missing(mocker):
    """A blank base-image listing must say why — it is almost always a missing
    compute.images.list permission on the public SchedMD project, which gcloud
    reports with a zero exit code."""
    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="test-project")
    mocker.patch("climorc.gcp.images.gcp_list_images", return_value="img\n")
    mocker.patch(
        "climorc.gcp.images.gcp_list_slurm_base_images",
        return_value=("", " - Required 'compute.images.list' permission for 'projects/schedmd-slurm-public'"),
    )
    result = runner.invoke(app, ["gcp", "image", "list"])
    assert result.exit_code == 0
    assert "compute.images.list" in result.output


# --- build ---


def test_build_image(mocker):
    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="test-proj")
    run_mock = mocker.patch("climorc.gcp.images.run")
    result = runner.invoke(app, ["gcp", "image", "build"])
    assert result.exit_code == 0, result.output
    cmds = [c.args[0] for c in run_mock.call_args_list]
    assert cmds[0] == ["packer", "init", "cesm-slurm.pkr.hcl"]
    assert cmds[1][:2] == ["packer", "build"]
    assert "project_id=test-proj" in cmds[1]
    assert "zone=xx-west1-b" in cmds[1]  # the default cluster's zone
    assert cmds[1][-1] == "cesm-slurm.pkr.hcl"
    assert "enable_observability=false" not in cmds[1]
    assert "image_family=cesm-slurm-rocky9" in cmds[1]  # default family
    # both packer calls run in the gcp bakery
    assert str(run_mock.call_args_list[1].kwargs["cwd"]).endswith("gcp/bakery/cesm-hpc")


def test_build_image_zone_and_no_observability(mocker):
    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="p")
    run_mock = mocker.patch("climorc.gcp.images.run")
    result = runner.invoke(app, ["gcp", "image", "build", "--zone", "us-central1-b", "--no-observability"])
    assert result.exit_code == 0, result.output
    build = run_mock.call_args_list[1].args[0]
    assert "zone=us-central1-b" in build
    assert "enable_observability=false" in build


def test_build_image_family(mocker):
    """A custom family must be what Packer publishes, or clusters that select it find nothing (#238)."""
    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="p")
    run_mock = mocker.patch("climorc.gcp.images.run")
    result = runner.invoke(app, ["gcp", "image", "build", "--family", "acme-slurm"])
    assert result.exit_code == 0, result.output
    assert "image_family=acme-slurm" in run_mock.call_args_list[1].args[0]


def test_build_image_failure(mocker):
    from climorc.exceptions import ClimorcError

    mocker.patch("climorc.gcp.images.check_gcp_authentication")
    mocker.patch("climorc.gcp.images.get_gcp_project_id", return_value="p")
    mocker.patch("climorc.gcp.images.run", side_effect=ClimorcError("packer boom"))
    result = runner.invoke(app, ["gcp", "image", "build"])
    assert result.exit_code == 1
    assert "Image build failed" in result.output
