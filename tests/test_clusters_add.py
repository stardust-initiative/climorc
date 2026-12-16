"""`climorc clusters add`: zone or region in, a registry entry out (cloud calls mocked)."""

import pytest
import yaml

from climorc import clusters

GCP_OFFERS = {
    "xx-mid1-a": {"h4d-standard-192"},
    "xx-mid1-b": {"h4d-standard-192", "h3-standard-88", "c2d-highcpu-112"},
    "xx-mid1-c": set(),
}
AWS_OFFERS = {
    "xx-south-1a": {"hpc6a.48xlarge"},
    "xx-south-1b": {"hpc7a.96xlarge", "hpc7a.48xlarge", "hpc6a.48xlarge"},
}


@pytest.fixture
def clouds(monkeypatch):
    from climorc.aws import auth as aws_auth
    from climorc.aws import invoke_aws_cli
    from climorc.gcp import auth as gcp_auth
    from climorc.gcp import invoke_gcp_cli

    monkeypatch.setattr(gcp_auth, "check_gcp_authentication", lambda: None)
    monkeypatch.setattr(gcp_auth, "get_gcp_project_id", lambda: "proj")
    monkeypatch.setattr(aws_auth, "check_aws_authentication", lambda profile="": None)
    monkeypatch.setattr(invoke_gcp_cli, "gcp_list_zones", lambda region, project: sorted(GCP_OFFERS))
    monkeypatch.setattr(invoke_gcp_cli, "gcp_list_machine_types", lambda zone, project: GCP_OFFERS[zone])
    monkeypatch.setattr(invoke_aws_cli, "aws_list_zones", lambda region, env: sorted(AWS_OFFERS))
    monkeypatch.setattr(invoke_aws_cli, "aws_list_instance_type_offerings", lambda az, region, env: AWS_OFFERS[az])
    monkeypatch.setattr(clusters, "_newest_aws_image", lambda region: "ami-0abc")


@pytest.mark.parametrize(
    ("place", "cloud"),
    [("us-central1", "gcp"), ("us-central1-a", "gcp"), ("eu-north-1", "aws"), ("eu-north-1b", "aws")],
)
def test_the_cloud_follows_from_the_place_name(place, cloud):
    assert clusters._infer_cloud(place) == cloud


def test_region_picks_the_zone_with_the_most_partitions_and_names_it(runner, cli_app, clouds, tmp_path, monkeypatch):
    path = tmp_path / "clusters.yaml"
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    r = runner.invoke(cli_app, ["clusters", "add", "--region", "xx-mid1", "--write"])
    assert r.exit_code == 0, r.output
    gcp = yaml.safe_load(path.read_text())["gcp"]
    assert gcp["default_cluster"] == "xxm1b"  # the first cluster of a cloud is its default
    assert list(gcp["clusters"]["xxm1b"]["partitions"]) == ["h4d", "h3", "c2d"]
    assert "cesm-xxm1b" in r.output


def test_aws_region_with_flags(runner, cli_app, clouds, tmp_path, monkeypatch):
    path = tmp_path / "clusters.yaml"
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    args = ["clusters", "add", "--region", "xx-south-1", "--dev", "--lustre-size", "2400", "--controller", "t3.xlarge"]
    r = runner.invoke(cli_app, [*args, "--write"])
    assert r.exit_code == 0, r.output
    entry = yaml.safe_load(path.read_text())["aws"]["clusters"]["xxs1b-dev"]
    assert entry["zone"] == "xx-south-1b" and entry["image"] == "ami-0abc"
    assert entry["partitions"] == {"hpc7a.96xlarge": {"default": True}, "hpc6a.48xlarge": {}}
    assert entry["lustre_size"] == 2400 and entry["controller"] == "t3.xlarge"
    assert "dev" not in entry  # the -dev alias already says so
    assert "offered; the family's largest size is used" in r.output


def test_a_taken_zone_is_skipped_and_an_explicit_one_refused(runner, cli_app, clouds, monkeypatch):
    from types import SimpleNamespace

    from climorc import registry

    real = clusters.settings
    mine = registry.normalize_gcp("mine", {"zone": "xx-mid1-b"}, prefix="p", project="proj")
    gcp = SimpleNamespace(cluster_configs={"mine": mine}, prefix="p", project="proj")
    monkeypatch.setattr(clusters, "settings", SimpleNamespace(gcp=gcp, aws=real.aws))

    r = runner.invoke(cli_app, ["clusters", "add", "--region", "xx-mid1"])
    assert r.exit_code == 0, r.output
    assert "has 'mine' already" in r.output and "xxm1a:" in r.output
    r = runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-b"])
    assert r.exit_code != 0 and "one cluster per zone and tier" in str(r.exception)
    # A dev cluster beside it is fine.
    assert runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-b", "--dev"]).exit_code == 0


def test_zone_or_region_not_both(runner, cli_app, clouds):
    r = runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-b", "--region", "xx-mid1"])
    assert r.exit_code != 0
