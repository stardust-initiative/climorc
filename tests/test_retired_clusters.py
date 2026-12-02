import pytest

from climorc import config
from climorc.exceptions import ClimorcError


def test_retired_is_inspectable_but_not_active(monkeypatch, runner, cli_app):
    monkeypatch.setattr(
        config,
        "_CLUSTERS",
        {"gcp": {"retired_clusters": {"old": {"cluster_name": "oldphysical", "zone": "europe-west1-c"}}}},
    )
    result = runner.invoke(cli_app, ["clusters", "retired", "old", "--cloud", "gcp"])
    assert result.exit_code == 0
    assert "oldphysical" in result.stdout
    assert config._cloud_clusters("gcp") == {}
    rendered = runner.invoke(cli_app, ["clusters", "render", "old", "--cloud", "gcp"])
    assert rendered.exit_code == 1
    assert "Unknown cluster" in rendered.stdout
    with pytest.raises(ClimorcError):
        config._find_cluster(config._cloud_clusters("gcp"), "old")


def test_collision_cannot_activate_retired_alias(monkeypatch):
    monkeypatch.setattr(
        config,
        "_CLUSTERS",
        {
            "gcp": {
                "clusters": {"old": {"zone": "europe-west1-c"}},
                "retired_clusters": {"old": {"cluster_name": "oldphysical"}},
            }
        },
    )
    with pytest.raises(ClimorcError, match="both active and retired"):
        config._cloud_clusters("gcp")


def test_retired_requires_identity_and_valid_cloud(monkeypatch):
    monkeypatch.setattr(config, "_CLUSTERS", {"gcp": {"retired_clusters": {"old": {}}}})
    with pytest.raises(ClimorcError, match="cluster_name"):
        config.retired_clusters("gcp")
    with pytest.raises(ClimorcError, match="Unknown cloud"):
        config.retired_clusters("typo")
