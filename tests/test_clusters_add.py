"""`climorc clusters zones/add/pin-names`: zones in, a registry entry out (cloud calls mocked)."""

import re
from types import SimpleNamespace

import pytest
import yaml

from climorc import clusters, discovery, registry

GCP_OFFERS = {
    "xx-mid1-a": {"h4d-standard-192"},
    "xx-mid1-b": {"h4d-standard-192", "h3-standard-88", "c2d-highcpu-112"},
    "xx-mid1-c": set(),
    "xx-mid1-d": {"c2d-highcpu-112", "c4d-highcpu-384"},
}
AWS_OFFERS = {
    "xx-south-1a": {"hpc6a.48xlarge"},
    "xx-south-1b": {"hpc7a.96xlarge", "hpc7a.48xlarge", "hpc6a.48xlarge"},
}


def plain(output: str) -> str:
    """CLI output without colour codes or terminal wrapping (CI colours its output)."""
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())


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


@pytest.fixture
def registry_of(monkeypatch):
    """Stand in a registry: its raw data (naming, entries) and the settings built from it."""

    def install(data: dict) -> None:
        naming = registry.naming_of(data)
        gcp_entries = (data.get("gcp") or {}).get("clusters") or {}
        aws_entries = (data.get("aws") or {}).get("clusters") or {}
        gcp = SimpleNamespace(
            prefix="p",
            project="proj",
            cluster_configs={
                a: registry.normalize_gcp(a, dict(e), prefix="p", project="proj", naming=naming)
                for a, e in gcp_entries.items()
            },
        )
        aws = SimpleNamespace(
            prefix="p",
            default_profile="",
            cluster_configs={
                a: registry.normalize_aws(a, dict(e), prefix="p", profile="", naming=naming)
                for a, e in aws_entries.items()
            },
        )
        monkeypatch.setattr(clusters, "settings", SimpleNamespace(gcp=gcp, aws=aws))
        monkeypatch.setattr(clusters, "registry_data", lambda: data)

    return install


@pytest.mark.parametrize(
    ("place", "cloud"),
    [("us-central1", "gcp"), ("us-central1-a", "gcp"), ("eu-north-1", "aws"), ("eu-north-1b", "aws")],
)
def test_the_cloud_follows_from_the_place_name(place, cloud):
    assert clusters._infer_cloud(place) == cloud


def test_a_fresh_registry_gets_zonal_names(runner, cli_app, clouds, registry_of, tmp_path, monkeypatch):
    registry_of({})
    path = tmp_path / "clusters.yaml"
    path.write_text("prefix: p  # the org\n")
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    r = runner.invoke(cli_app, ["clusters", "add", "--zone", "xx-mid1-b", "--write"])
    assert r.exit_code == 0, r.output
    data = yaml.safe_load(path.read_text())
    assert data["naming"] == "zonal"
    assert list(data)[:2] == ["prefix", "naming"]  # next to the prefix
    assert "# the org" in path.read_text()
    assert data["gcp"]["default_cluster"] == "xxm1b"  # the first cluster of a cloud is its default
    assert list(data["gcp"]["clusters"]["xxm1b"]["partitions"]) == ["h4d", "h3", "c2d"]
    assert "cesm-xxm1b" in plain(r.output) and "p-model-data-xxm1b" in plain(r.output)


def test_the_zone_is_required(runner, cli_app, clouds, registry_of):
    registry_of({})
    r = runner.invoke(cli_app, ["clusters", "add"])
    assert r.exit_code != 0 and "--zone" in plain(r.output)
    assert runner.invoke(cli_app, ["clusters", "add", "--region", "xx-mid1"]).exit_code != 0


def test_aws_zone_with_flags(runner, cli_app, clouds, registry_of, tmp_path, monkeypatch):
    registry_of({})
    path = tmp_path / "clusters.yaml"
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    args = ["clusters", "add", "-z", "xx-south-1b", "--dev", "--lustre-size", "2400", "--controller", "t3.xlarge"]
    r = runner.invoke(cli_app, [*args, "--write"])
    assert r.exit_code == 0, r.output
    entry = yaml.safe_load(path.read_text())["aws"]["clusters"]["xxs1b-dev"]
    assert entry["zone"] == "xx-south-1b" and entry["image"] == "ami-0abc"
    assert entry["partitions"] == {"hpc7a.96xlarge": {"default": True}, "hpc6a.48xlarge": {}}
    assert entry["lustre_size"] == 2400 and entry["controller"] == "t3.xlarge"
    assert "dev" not in entry  # the -dev alias already says so
    assert entry["accounting"] is True  # job history needs Slurm accounting; AWS keeps it in RDS
    assert "offered; the family's largest size is used" in plain(r.output)


def test_aws_accounting_can_be_left_out(runner, cli_app, clouds, registry_of, tmp_path, monkeypatch):
    registry_of({})
    path = tmp_path / "clusters.yaml"
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    r = runner.invoke(cli_app, ["clusters", "add", "-z", "xx-south-1b", "--no-accounting", "--write"])
    assert r.exit_code == 0, r.output
    assert "accounting" not in yaml.safe_load(path.read_text())["aws"]["clusters"]["xxs1b"]


def test_gcp_entries_carry_no_accounting_key(runner, cli_app, clouds, registry_of, tmp_path, monkeypatch):
    registry_of({})
    path = tmp_path / "clusters.yaml"
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    assert runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-b", "--write"]).exit_code == 0
    assert "accounting" not in yaml.safe_load(path.read_text())["gcp"]["clusters"]["xxm1b"]


def test_a_zone_nothing_can_be_built_in_says_what_it_offers(runner, cli_app, clouds, registry_of):
    registry_of({})
    r = runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-d"])
    assert r.exit_code != 0
    assert "c4d, c2d" in str(r.exception) and "clusters zones xx-mid1" in str(r.exception)


def test_zonal_names_hold_one_prod_and_one_dev_per_zone(runner, cli_app, clouds, registry_of):
    registry_of({"naming": "zonal", "gcp": {"clusters": {"mine": {"zone": "xx-mid1-b"}}}})
    r = runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-b"])
    assert r.exit_code != 0 and "one prod and one dev" in str(r.exception)
    assert runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-b", "--dev"]).exit_code == 0
    # Another zone of the same region is its own: a second prod cluster is fine.
    assert runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-a"]).exit_code == 0


def test_regional_names_refuse_a_second_cluster_of_a_tier_in_the_region(runner, cli_app, clouds, registry_of):
    registry_of({"gcp": {"clusters": {"mine": {"zone": "xx-mid1-b"}}}})
    r = runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-a"])
    assert r.exit_code != 0
    msg = str(r.exception)
    assert "gcs_bucket 'p-model-data-xxm1' is mine's" in msg and "pin-names" in msg
    assert runner.invoke(cli_app, ["clusters", "add", "-z", "xx-mid1-a", "--dev"]).exit_code == 0


def test_zones_lists_what_each_zone_offers_and_has_room_for(runner, cli_app, clouds, registry_of):
    registry_of({"gcp": {"clusters": {"mine": {"zone": "xx-mid1-b"}}}})
    r = runner.invoke(cli_app, ["clusters", "zones", "xx-mid1"])
    assert r.exit_code == 0, r.output
    out = plain(r.output)
    assert "naming: regional" in out
    assert "xx-mid1-c offers no HPC family" in out
    assert "xx-mid1-d offers c4d, c2d builds nothing (no blueprint template wires c4d+c2d" in out
    # Regional: xx-mid1-a's prod would take mine's bucket; its dev is free.
    a = out[out.index("xx-mid1-a") : out.index("xx-mid1-b")]
    assert "prod taken" in a and "mine's" in a and "dev free" in a


def test_pin_names_keeps_every_name_and_switches_to_zonal(tmp_path, monkeypatch):
    data = {
        "prefix": "p",
        "gcp": {
            "clusters": {
                "a": {"zone": "xx-mid1-b"},
                "a-dev": {"zone": "xx-mid1-b", "lustre_name": "own-lustre"},
                "b": {"zone": "xx-west2-c", "bucket": "kept"},
            }
        },
        "aws": {"clusters": {"s": {"zone": "xx-south-1b", "partitions": ["hpc7a.96xlarge"]}}},
    }
    kw = {"gcp": {"prefix": "p", "project": "proj"}, "aws": {"prefix": "p", "profile": ""}}
    pins = registry.pin_names(data, kw)
    assert pins["gcp"]["a"] == {"bucket": "p-model-data-xxm1", "network": "cesm-vpc-xxm1", "lustre_name": "cesm-lustre"}
    assert "lustre_name" not in pins["gcp"]["a-dev"]  # already pinned
    assert pins["aws"]["s"] == {"bucket": "p-model-data-xxs1", "project_name": "cesm-hpc"}

    path = tmp_path / "clusters.yaml"
    path.write_text("# my fleet\n" + yaml.safe_dump(data, sort_keys=False))
    discovery.apply_pins(path, pins)
    after = yaml.safe_load(path.read_text())
    assert after["naming"] == "zonal" and path.read_text().startswith("# my fleet")
    for cloud in ("gcp", "aws"):
        for alias, entry in data[cloud]["clusters"].items():
            norm = registry.normalize_gcp if cloud == "gcp" else registry.normalize_aws
            before = norm(alias, dict(entry), naming="regional", **kw[cloud])
            now = norm(alias, dict(after[cloud]["clusters"][alias]), naming="zonal", **kw[cloud])
            assert {k: v for k, v in now.items() if k != "naming"} == {
                k: v for k, v in before.items() if k != "naming"
            }, alias


def test_zonal_names_carry_the_zone_on_both_clouds():
    g = registry.normalize_gcp("g", {"zone": "xx-mid1-b", "dev": True}, prefix="p", project="q", naming="zonal")
    assert (g["gcs_bucket"], g["network_name"], g["lustre_name"]) == (
        "p-model-data-xxm1b-dev",
        "cesm-vpc-xxm1b-dev",
        "cesm-lustre-xxm1b-dev",
    )
    a = registry.normalize_aws(
        "a", {"zone": "xx-south-1b", "partitions": ["hpc7a.96xlarge"]}, prefix="p", profile="", naming="zonal"
    )
    assert (a["s3_bucket"], a["ssm_bucket"], a["project_name"]) == (
        "p-model-data-xxs1b",
        "p-model-data-xxs1b",
        "cesm-hpc-xxs1b",
    )


def test_an_unknown_naming_scheme_is_an_error():
    with pytest.raises(Exception, match="naming"):
        registry.naming_of({"naming": "per-zone"})
