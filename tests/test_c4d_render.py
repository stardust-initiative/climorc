"""C4D wiring and regression protection for existing production renderings."""

import pytest

from climorc import registry, workspace
from climorc.exceptions import ClimorcError


def config(**kw):
    return registry.normalize_gcp(
        "euw4", {"zone": "europe-west4-b", "shape": "multi-c4d", **kw}, prefix="acme", project="acme-cloud"
    )


def test_c4d_retained_capacity_and_wiring():
    cfg = config(nodes={"c4d": 3}, blueprint_vars={"c4d_static_nodes": 3})
    bp = workspace.render_blueprint(cfg)
    mods = {m["id"]: m for g in bp["deployment_groups"] for m in g["modules"]}
    v = bp["vars"]
    assert (v["c4d_static_nodes"], v["c4d_dynamic_nodes"]) == (3, 0)
    assert v["c4d_machine_type"] == "c4d-highcpu-384"
    assert v["c4d_disk_type"] == "hyperdisk-balanced"
    assert v["c4d_placement_max_distance"] == 1
    n = mods["c4d_nodeset"]
    assert n["use"] == ["network"]
    assert n["settings"]["advanced_machine_features"] == {"threads_per_core": 1}
    assert n["settings"]["bandwidth_tier"] == "tier_1_enabled"
    assert n["settings"]["enable_placement"] is True
    assert "c4d_partition" in mods["slurm_controller"]["use"]
    assert mods["c4d_partition"]["use"] == ["c4d_nodeset"]
    part = next(p for p in workspace._partition_vars(cfg) if p["name"] == "c4d")
    assert part["cores"] == 192
    assert part["rdma"] is False
    assert part["march"] == "znver3"


def test_legacy_modules_and_vars_are_unchanged():
    old = workspace.render_blueprint(config(shape="multi"))
    new = workspace.render_blueprint(config())
    assert all(new["vars"][k] == v for k, v in old["vars"].items())
    mods = {m["id"]: m for g in new["deployment_groups"] for m in g["modules"]}
    for g in old["deployment_groups"]:
        for m in g["modules"]:
            candidate = mods[m["id"]]
            if m["id"] == "slurm_controller":
                candidate["use"].remove("c4d_partition")
            assert candidate == m


@pytest.mark.parametrize("count", [-1, 4, True, "3"])
def test_invalid_retention_rejected(count):
    with pytest.raises(ClimorcError, match="integer counts"):
        workspace.render_blueprint(config(blueprint_vars={"c4d_static_nodes": count}))


def test_explicit_partitions_resolve_and_ceiling_cannot_be_bypassed():
    cfg = registry.normalize_gcp(
        "euw4",
        {
            "zone": "europe-west4-b",
            "partitions": ["h4d", "h3", "c2d", "c4d"],
            "blueprint_vars": {"c4d_static_nodes": 2, "c4d_dynamic_nodes": 99},
        },
        prefix="acme",
        project="acme-cloud",
    )
    assert cfg["shape"] == "multi-c4d"
    assert workspace.render_blueprint(cfg)["vars"]["c4d_dynamic_nodes"] == 1


def test_c4d_cime_machine_and_batch_are_consistent():
    from xml.etree import ElementTree as ET

    from tests.test_cime_templates import render

    root = ET.fromstring(render("config_machines.xml", shape="multi-c4d"))
    machine = root.find("./machine[@MACH='gcp-cluster-toolkit-c4d']")
    assert machine is not None
    assert machine.findtext("MAX_TASKS_PER_NODE") == "192"
    assert machine.findtext("MAX_MPITASKS_PER_NODE") == "192"
    batch = ET.fromstring(render("config_batch.xml", shape="multi-c4d"))
    stanza = batch.find("./batch_system[@MACH='gcp-cluster-toolkit-c4d']")
    assert stanza is not None
    assert any(q.text == "c4d" for q in stanza.iter("queue"))


def test_discovery_can_select_extended_shape_when_c4d_is_offered():
    from climorc import discovery

    parts, dropped = discovery.gcp_buildable_partitions(["h4d", "h3", "c2d", "c4d"])
    assert parts == ["h4d", "h3", "c2d", "c4d"]
    assert dropped == []


def test_sparse_retained_partition_does_not_leak_into_new_nodeset():
    cfg = registry.normalize_gcp(
        "test",
        {
            "zone": "europe-west4-b",
            "partitions": {
                "h4d": {},
                "h3": {},
                "c2d": {"partition_conf": {"Nodes": "test-c2dnodeset-[4-6,8-9]", "SuspendTime": "INFINITE"}},
                "c4d": {"max_nodes": 3},
            },
        },
        prefix="acme",
        project="acme-cloud",
    )
    bp = workspace.render_blueprint(cfg)
    modules = {m["id"]: m for g in bp["deployment_groups"] for m in g["modules"]}
    assert modules["c2d_partition"]["settings"]["partition_conf"] == {
        "Nodes": "test-c2dnodeset-[4-6,8-9]",
        "SuspendTime": "INFINITE",
    }
    assert "partition_conf" not in modules["c4d_partition"]["settings"]
    assert modules["c2d_nodeset"]["settings"]["node_count_static"] == 0


@pytest.mark.parametrize("conf", [[], None, {"SuspendTime": 300}])
def test_partition_conf_requires_string_values(conf):
    with pytest.raises(ClimorcError, match="string-to-string"):
        registry.normalize_gcp(
            "test",
            {"zone": "europe-west4-b", "partitions": {"h4d": {"partition_conf": conf}}},
            prefix="acme",
            project="acme-cloud",
        )
