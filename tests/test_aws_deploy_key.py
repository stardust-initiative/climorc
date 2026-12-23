"""Tests for climorc.aws.deploy_key — store a deploy key in Secrets Manager."""

from types import SimpleNamespace

from typer.testing import CliRunner

from climorc.app import app
from climorc.exceptions import ClimorcError

runner = CliRunner()


def _keyfile(tmp_path):
    f = tmp_path / "deploy-key"
    f.write_text("PRIVATE-KEY")
    return f


def test_create_new_secret(mocker, tmp_path):
    key = _keyfile(tmp_path)
    mocker.patch("climorc.aws.deploy_key.check_aws_authentication")
    run_mock = mocker.patch("climorc.aws.deploy_key.run", return_value=SimpleNamespace(returncode=0))
    result = runner.invoke(app, ["aws", "deploy-key", "create", "--file", str(key)])
    assert result.exit_code == 0, result.output
    cmds = [c.args[0] for c in run_mock.call_args_list]
    assert len(cmds) == 1  # create-secret succeeded — no put-secret-value fallback
    assert cmds[0][:3] == ["aws", "secretsmanager", "create-secret"]
    assert "cesm-github-deploy-key" in cmds[0]  # default secret name
    assert f"file://{key}" in cmds[0]


def test_create_existing_secret_falls_back_to_put(mocker, tmp_path):
    key = _keyfile(tmp_path)
    mocker.patch("climorc.aws.deploy_key.check_aws_authentication")

    def fake_run(cmd, **kw):
        # create-secret fails (already exists); put-secret-value succeeds.
        return SimpleNamespace(returncode=255 if cmd[2] == "create-secret" else 0)

    run_mock = mocker.patch("climorc.aws.deploy_key.run", side_effect=fake_run)
    result = runner.invoke(app, ["aws", "deploy-key", "create", "--file", str(key)])
    assert result.exit_code == 0, result.output
    cmds = [c.args[0] for c in run_mock.call_args_list]
    assert len(cmds) == 2
    assert cmds[1][:3] == ["aws", "secretsmanager", "put-secret-value"]


def test_create_with_name_and_profile(mocker, tmp_path):
    key = _keyfile(tmp_path)
    mocker.patch("climorc.aws.deploy_key.check_aws_authentication")
    run_mock = mocker.patch("climorc.aws.deploy_key.run", return_value=SimpleNamespace(returncode=0))
    result = runner.invoke(
        app, ["aws", "deploy-key", "create", "--file", str(key), "--name", "my-key", "--profile", "acme"]
    )
    assert result.exit_code == 0, result.output
    cmd = run_mock.call_args_list[0].args[0]
    assert "my-key" in cmd
    assert "--profile" in cmd and "acme" in cmd


def test_missing_key_file_errors(mocker):
    # typer's exists=True rejects a nonexistent file before the command runs.
    run_mock = mocker.patch("climorc.aws.deploy_key.run")
    result = runner.invoke(app, ["aws", "deploy-key", "create", "--file", "/nope/key"])
    assert result.exit_code != 0
    run_mock.assert_not_called()


def test_put_failure_exits_1(mocker, tmp_path):
    key = _keyfile(tmp_path)
    mocker.patch("climorc.aws.deploy_key.check_aws_authentication")

    def fake_run(cmd, **kw):
        if cmd[2] == "create-secret":
            return SimpleNamespace(returncode=255)
        raise ClimorcError("put failed")

    mocker.patch("climorc.aws.deploy_key.run", side_effect=fake_run)
    result = runner.invoke(app, ["aws", "deploy-key", "create", "--file", str(key)])
    assert result.exit_code == 1
    assert "Storing deploy key failed" in result.output


def test_replicate_every_cesm_mods_key_to_the_new_region(mocker):
    mocker.patch("climorc.aws.deploy_key.check_aws_authentication")
    mocker.patch("climorc.aws.deploy_key.registry_deploy_key_names", return_value=["k1", "k2"])
    run_mock = mocker.patch("climorc.aws.deploy_key.run")
    result = runner.invoke(
        app, ["aws", "deploy-key", "replicate", "--to-region", "xx-west-1", "--region", "xx-north-1", "--profile", ""]
    )
    assert result.exit_code == 0, result.output
    cmds = [c.args[0] for c in run_mock.call_args_list]
    assert [c[c.index("--secret-id") + 1] for c in cmds] == ["k1", "k2"]
    for c in cmds:
        assert c[:3] == ["aws", "secretsmanager", "replicate-secret-to-regions"]
        assert "Region=xx-west-1" in c and c[c.index("--region") + 1] == "xx-north-1"
        # The value never passes through climorc: no get-secret-value anywhere.
        assert "get-secret-value" not in c


def test_registry_deploy_key_names_come_from_cesm_mods():
    from climorc.registry import cesm_mods_secret_names

    mods = {"secret": "a", "aliases": {"x": {"url": "u", "secret": "b"}, "y": {"url": "v"}, "z": {"secret": "a"}}}
    assert cesm_mods_secret_names(mods) == ["a", "b"]
    assert cesm_mods_secret_names(None) == []
