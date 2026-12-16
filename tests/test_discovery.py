"""Composing a cluster entry from what a zone actually offers.

The gap this closes: knowing a zone has h3 is useless if you still have to hand-write
the entry. Resolution happens once, here, and what gets written down is what gets
rendered -- a blueprint must not change shape later because a cloud added a family.
"""

import pytest
import yaml

from climorc import discovery, machines
from climorc.exceptions import ClimorcError

EUW4B = {"h4d-standard-192", "h3-standard-88", "c2d-highcpu-112", "n2-standard-8"}
USC1B = {"h4d-standard-192", "c2d-highcpu-112"}  # no h3, verified against the live API
BARREN = {"n2-standard-8"}


def test_only_families_climorc_can_wire_are_offered():
    assert discovery.gcp_partitions_for_zone(EUW4B) == ["h4d", "h3", "c2d"]
    assert discovery.gcp_partitions_for_zone(USC1B) == ["h4d", "c2d"]
    assert discovery.gcp_partitions_for_zone(BARREN) == []


def test_partition_order_is_the_capability_table_not_the_api():
    """The default partition must be deterministic.

    Ordering by the table means h4d beats h3 beats c2d on preference (RDMA, then core
    count), rather than by whatever order the API happened to return.
    """
    shuffled = set(reversed(sorted(EUW4B)))
    assert discovery.gcp_partitions_for_zone(shuffled) == [
        name for name, family in machines.GCP_FAMILIES.items() if family["machine_type"] in shuffled
    ]


def test_the_first_partition_is_marked_default():
    entry = discovery.gcp_entry("xx-east1-b", ["h4d", "c2d"])
    assert entry["partitions"]["h4d"] == {"default": True}
    assert entry["partitions"]["c2d"] == {}


def test_a_zone_offering_nothing_usable_is_an_error_not_an_empty_entry():
    with pytest.raises(ClimorcError, match="no machine family"):
        discovery.gcp_entry("nowhere-1-a", [])


def test_aws_picks_the_largest_size_of_each_family_offered():
    offered = {"hpc7a.48xlarge", "hpc7a.96xlarge", "hpc6a.48xlarge", "t3.micro"}
    assert discovery.aws_compute_for_az(offered) == ["hpc7a.96xlarge", "hpc6a.48xlarge"]
    entry = discovery.aws_entry("xx-north-1b", discovery.aws_compute_for_az(offered))
    assert entry["partitions"] == {"hpc7a.96xlarge": {"default": True}, "hpc6a.48xlarge": {}}


def test_writing_an_entry_preserves_the_rest_of_the_registry(tmp_path):
    reg = tmp_path / "clusters.yaml"
    reg.write_text(
        yaml.safe_dump({"prefix": "acme", "gcp": {"default_cluster": "a", "clusters": {"a": {"zone": "z"}}}})
    )
    discovery.add_to_registry(reg, "gcp", "b", {"zone": "xx-east1-a"})
    doc = yaml.safe_load(reg.read_text())
    assert doc["prefix"] == "acme"
    assert set(doc["gcp"]["clusters"]) == {"a", "b"}
    # An existing default_cluster must not be hijacked by a newly added one.
    assert doc["gcp"]["default_cluster"] == "a"


def test_writing_refuses_to_clobber_an_existing_alias(tmp_path):
    """Overwriting a cluster definition because someone reran a command is not
    a recoverable mistake."""
    reg = tmp_path / "clusters.yaml"
    reg.write_text(yaml.safe_dump({"gcp": {"clusters": {"a": {"zone": "original"}}}}))
    with pytest.raises(ClimorcError, match="already exists"):
        discovery.add_to_registry(reg, "gcp", "a", {"zone": "new"})
    assert yaml.safe_load(reg.read_text())["gcp"]["clusters"]["a"]["zone"] == "original"


def test_writing_into_a_fresh_registry_sets_the_default_cluster(tmp_path):
    reg = tmp_path / "clusters.yaml"
    discovery.add_to_registry(reg, "gcp", "first", {"zone": "xx-east1-a"})
    doc = yaml.safe_load(reg.read_text())
    assert doc["gcp"]["default_cluster"] == "first"


# --- buildable != offered (#247) ------------------------------------------- #


def test_offered_is_narrowed_to_a_set_a_template_can_wire():
    """xx-east1-b offers h4d + c2d, but {h4d, c2d} matches no blueprint template.

    Composing it anyway produced an entry `normalize_gcp` rejected — from the command
    whose job is to compose a working one (#247).
    """
    parts, dropped = discovery.gcp_buildable_partitions(["h4d", "c2d"])
    assert parts == ["h4d"]
    assert dropped == ["c2d"]


def test_a_zone_with_the_full_set_keeps_all_three():
    parts, dropped = discovery.gcp_buildable_partitions(["h4d", "h3", "c2d"])
    assert parts == ["h4d", "h3", "c2d"]
    assert dropped == []


def test_the_largest_covered_subset_wins():
    """Not merely 'h4d always': when multi fits, multi is the better answer."""
    full, _ = discovery.gcp_buildable_partitions(["h4d", "h3", "c2d"])
    assert len(full) == 3


def test_a_zone_without_h4d_builds_nothing():
    """Every template needs h4d, so c2d-only is not a cluster climorc can wire."""
    parts, dropped = discovery.gcp_buildable_partitions(["c2d"])
    assert parts == []
    assert dropped == ["c2d"]


@pytest.mark.parametrize("offered", [["h4d", "c2d"], ["h4d", "h3", "c2d"], ["h4d"]])
def test_everything_composed_survives_the_registry(offered):
    """The composer and the resolver must agree, for every zone shape we can meet."""
    from climorc import registry

    parts, _ = discovery.gcp_buildable_partitions(offered)
    entry = discovery.gcp_entry("us-east1-b", parts)
    cfg = registry.normalize_gcp("probe", entry, prefix="p", project="proj")
    assert cfg["partitions"] == parts


# --- `clusters discover` names a running AWS cluster's compute type ------------ #


def _pcluster_stub(describe_ok=True):
    import json as _json
    import subprocess as _sp

    def run(cmd, **_kw):
        if "list-clusters" in cmd:
            body = {"clusters": [{"clusterName": "cesm-xxn1b-prod", "region": "xx-north-1"}]}
            return _sp.CompletedProcess(cmd, 0, _json.dumps(body), "")
        if "describe-cluster" in cmd and describe_ok:
            return _sp.CompletedProcess(cmd, 0, _json.dumps({"clusterConfiguration": {"url": "https://x/c.yaml"}}), "")
        return _sp.CompletedProcess(cmd, 1, "", "denied")

    return run


class _Resp:
    def __init__(self, body: bytes):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_discovered_aws_entry_pins_the_running_queues(monkeypatch):
    import urllib.request

    from climorc import clusters

    conf = b"""Scheduling:
  SlurmQueues:
    - Name: production
      ComputeResources:
        - Name: hpc
          InstanceType: hpc7a.48xlarge
          MaxCount: 50
    - Name: other
      ComputeResources:
        - Name: other
          InstanceType: hpc6a.48xlarge
          MaxCount: 10
"""
    monkeypatch.setattr(clusters.subprocess, "run", _pcluster_stub())
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout=0: _Resp(conf))
    partitions = {
        "production": {"type": "hpc7a.48xlarge", "max_nodes": 50, "compute_resource": "hpc", "default": True},
        "other": {"type": "hpc6a.48xlarge", "max_nodes": 10},
    }
    # Alias by the naming rule; the running name predates it, so it is pinned.
    assert clusters._discover_aws("xx-north-1") == {
        "xxn1b": {"zone": "xx-north-1b", "cluster_name": "cesm-xxn1b-prod", "partitions": partitions}
    }


def test_an_unreadable_aws_config_leaves_compute_for_the_operator(monkeypatch):
    from climorc import clusters

    monkeypatch.setattr(clusters.subprocess, "run", _pcluster_stub(describe_ok=False))
    # No guessed type: the entry fails to load until the operator names one.
    assert clusters._discover_aws("xx-north-1") == {"xxn1b": {"zone": "xx-north-1b", "cluster_name": "cesm-xxn1b-prod"}}
