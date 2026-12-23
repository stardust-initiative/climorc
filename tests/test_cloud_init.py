"""`climorc gcp init` / `climorc aws init`: settings into clusters.yaml, read-only checks."""

import yaml

from climorc import init


def test_aws_init_writes_prefix_and_profile_and_reports_checks(runner, cli_app, tmp_path, monkeypatch):
    path = tmp_path / "root" / "clusters.yaml"
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    probes = []
    monkeypatch.setattr(init, "_ok", lambda cmd, env=None: probes.append(cmd) or "head-bucket" not in cmd)
    monkeypatch.setattr("climorc.aws.invoke_aws_cli.newest_cesm_ami", lambda region, env: "ami-1")
    r = runner.invoke(cli_app, ["aws", "init", "--prefix", "acme", "--profile", "acme", "--region", "xx-north-1"])
    assert r.exit_code == 0, r.output
    doc = yaml.safe_load(path.read_text())
    assert doc["prefix"] == "acme" and doc["aws"]["profile"] == "acme"
    assert (path.parent / ".env").is_file() and (path.parent / ".env.local").is_file()
    assert "create-bucket --bucket acme-tfstate" in r.output  # the fix for the failing check
    assert any("ParallelClusterApi" in c for c in probes)


def test_init_keeps_what_is_there_and_needs_a_prefix(runner, cli_app, tmp_path, monkeypatch):
    path = tmp_path / "clusters.yaml"
    path.write_text("# mine\ngcp:\n  project: p1   # keep\n  clusters: {}\n")
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    monkeypatch.setattr(init, "_ok", lambda cmd, env=None: True)
    r = runner.invoke(cli_app, ["gcp", "init"])
    assert r.exit_code != 0  # no prefix anywhere yet
    r = runner.invoke(cli_app, ["gcp", "init", "--prefix", "acme"])
    assert r.exit_code == 0, r.output
    text = path.read_text()
    assert "# mine" in text and "project: p1   # keep" in text and "prefix: acme" in text
    assert "gs://acme-tfstate" in r.output


def test_init_starts_a_new_registry_on_zonal_names_and_leaves_an_existing_one(runner, cli_app, tmp_path, monkeypatch):
    monkeypatch.setattr(init, "_ok", lambda cmd, env=None: True)
    fresh = tmp_path / "fresh.yaml"
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(fresh))
    assert runner.invoke(cli_app, ["gcp", "init", "--prefix", "acme", "--project", "p"]).exit_code == 0
    assert yaml.safe_load(fresh.read_text())["naming"] == "zonal"

    # Clusters built under the old names keep them: no `naming:` is written.
    old = tmp_path / "old.yaml"
    old.write_text("prefix: acme\ngcp:\n  clusters:\n    x: {zone: xx-mid1-b}\n")
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(old))
    assert runner.invoke(cli_app, ["gcp", "init", "--project", "p"]).exit_code == 0
    assert "naming" not in yaml.safe_load(old.read_text())


def test_aws_init_checks_the_regional_ami_and_deploy_keys(runner, cli_app, tmp_path, monkeypatch):
    """AMIs and secrets are regional: a first cluster in a region needs its own copies."""
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(tmp_path / "clusters.yaml"))
    monkeypatch.setattr(init, "_ok", lambda cmd, env=None: "describe-secret" not in cmd)
    monkeypatch.setattr("climorc.aws.invoke_aws_cli.newest_cesm_ami", lambda region, env: "")
    monkeypatch.setattr("climorc.aws.deploy_key.registry_deploy_key_names", lambda: ["mods-key"])
    r = runner.invoke(cli_app, ["aws", "init", "--prefix", "acme", "--profile", "acme", "--region", "xx-west-1"])
    assert r.exit_code == 0, r.output
    out = " ".join(r.output.split())
    assert "climorc aws image copy --to-region xx-west-1" in out
    assert "Deploy key 'mods-key' in xx-west-1" in out
    assert "climorc aws deploy-key replicate --to-region xx-west-1" in out
