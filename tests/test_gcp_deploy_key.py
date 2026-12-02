"""Tests for climorc.gcp.deploy_key — store a deploy key in Secret Manager."""

from types import SimpleNamespace

from typer.testing import CliRunner

from climorc.app import app
from climorc.exceptions import ClimorcError

runner = CliRunner()


def _keyfile(tmp_path):
    f = tmp_path / "deploy-key"
    f.write_text("PRIVATE-KEY")
    return f


def test_create(mocker, tmp_path):
    key = _keyfile(tmp_path)
    mocker.patch("climorc.gcp.deploy_key.check_gcp_authentication")
    mocker.patch("climorc.gcp.deploy_key.get_gcp_project_id", return_value="test-proj")
    run_mock = mocker.patch("climorc.gcp.deploy_key.run", return_value=SimpleNamespace(returncode=0))
    result = runner.invoke(app, ["gcp", "deploy-key", "create", "--file", str(key)])
    assert result.exit_code == 0, result.output
    cmds = [c.args[0] for c in run_mock.call_args_list]
    assert cmds[0][:3] == ["gcloud", "secrets", "create"]
    assert "cesm-github-deploy-key" in cmds[0]
    assert "--project=test-proj" in cmds[0]
    assert cmds[1][:4] == ["gcloud", "secrets", "versions", "add"]
    assert f"--data-file={key}" in cmds[1]
    assert "--project=test-proj" in cmds[1]


def test_create_custom_name(mocker, tmp_path):
    key = _keyfile(tmp_path)
    mocker.patch("climorc.gcp.deploy_key.check_gcp_authentication")
    mocker.patch("climorc.gcp.deploy_key.get_gcp_project_id", return_value="p")
    run_mock = mocker.patch("climorc.gcp.deploy_key.run", return_value=SimpleNamespace(returncode=0))
    result = runner.invoke(app, ["gcp", "deploy-key", "create", "--file", str(key), "--name", "mods-key"])
    assert result.exit_code == 0, result.output
    assert "mods-key" in run_mock.call_args_list[0].args[0]


def test_missing_key_file_errors(mocker):
    run_mock = mocker.patch("climorc.gcp.deploy_key.run")
    result = runner.invoke(app, ["gcp", "deploy-key", "create", "--file", "/nope/key"])
    assert result.exit_code != 0
    run_mock.assert_not_called()


def test_versions_add_failure_exits_1(mocker, tmp_path):
    key = _keyfile(tmp_path)
    mocker.patch("climorc.gcp.deploy_key.check_gcp_authentication")
    mocker.patch("climorc.gcp.deploy_key.get_gcp_project_id", return_value="p")

    def fake_run(cmd, **kw):
        if cmd[2] == "versions":
            raise ClimorcError("add failed")
        return SimpleNamespace(returncode=0)

    mocker.patch("climorc.gcp.deploy_key.run", side_effect=fake_run)
    result = runner.invoke(app, ["gcp", "deploy-key", "create", "--file", str(key)])
    assert result.exit_code == 1
    assert "Storing deploy key failed" in result.output
