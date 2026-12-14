"""The capability table is the single source; nothing may disagree with it."""

import pytest
import yaml

from climorc import machines, registry, workspace
from climorc.exceptions import ClimorcError
from climorc.utils.paths import tool_root

BLUEPRINTS = tool_root() / "gcp" / "terraform" / "cesm-hpc" / "blueprints"


def test_cores_are_physical_not_vcpus():
    """CESM places one rank per physical core; SMT is what makes the two differ.

    c2d-highcpu-112 is 112 vCPUs over 56 cores and Slurm reports 56 (verified on a
    live cluster). Reading vCPUs here is issue #223.
    """
    assert machines.cores("h4d") == 192
    assert machines.cores("h3") == 88
    assert machines.cores("c2d") == 56
    # Only the SMT-enabled family may have cores != its type's vCPU count.
    assert machines.GCP_FAMILIES["c2d"]["smt"] is True
    assert not machines.GCP_FAMILIES["h4d"]["smt"]
    assert not machines.GCP_FAMILIES["h3"]["smt"]


def test_registry_tables_derive_from_the_capability_table():
    """The registry must not carry its own copy of these facts."""
    assert {p: f["cores"] for p, f in machines.GCP_FAMILIES.items()} == registry.TASKS_PER_NODE
    assert {p: f["machine_type"] for p, f in machines.GCP_FAMILIES.items()} == registry.MACHINE_TYPES
    assert {t: f["cores"] for t, f in machines.AWS_FAMILIES.items()} == registry.AWS_TASKS_PER_NODE


def test_unknown_family_is_rejected_by_name():
    """A silent default would place the wrong rank count on a node — the #223 failure."""
    try:
        machines.gcp_family("gpu")
    except ClimorcError as exc:
        assert "gpu" in str(exc) and "h4d" in str(exc)
    else:
        raise AssertionError("expected ClimorcError")


def test_blueprint_templates_hold_no_machine_or_disk_type():
    """Templates leave every machine/disk type to the renderer, which reads the table.

    These lived in the templates in triplicate before the table existed, and drifted
    (#224). Now machines.py is the only place an instance type is written.
    """
    for template in ("multi.yaml", "h4d.yaml"):
        v = yaml.safe_load((BLUEPRINTS / template).read_text())["vars"]
        typed = {k: x for k, x in v.items() if k.endswith(("_machine_type", "_disk_type"))}
        assert typed and all(x == workspace.RENDERED for x in typed.values()), (template, typed)
        for key in ("region", "zone"):
            assert v[key] == workspace.RENDERED, (template, key)


def test_rendered_blueprints_take_types_from_the_table():
    for shape, partitions in (("multi", {"h4d": {"default": True}, "h3": {}, "c2d": {}}), ("h4d", None)):
        entry = {"zone": "xx-west1-b", **({"partitions": partitions} if partitions else {"shape": shape})}
        cfg = registry.normalize_gcp("c", entry, prefix="p", project="proj")
        v = workspace.render_blueprint(cfg)["vars"]
        for part in cfg["partitions"]:
            fam = machines.GCP_FAMILIES[part]
            assert v[f"{part}_machine_type"] == fam["machine_type"], (shape, part)
            assert v[f"{part}_disk_type"] == fam["disk_type"], (shape, part)


def test_an_unrendered_blueprint_var_stops_the_render(monkeypatch):
    """A placeholder must never reach gcluster: a zone left as text is a cluster nowhere."""
    cfg = registry.normalize_gcp("c", {"zone": "xx-west1-b", "shape": "h4d"}, prefix="p", project="proj")
    real = yaml.safe_load

    def with_extra(text):
        doc = real(text)
        if isinstance(doc, dict) and "vars" in doc:
            doc["vars"]["new_knob"] = workspace.RENDERED
        return doc

    monkeypatch.setattr(workspace.yaml, "safe_load", with_extra)
    with pytest.raises(ClimorcError, match="new_knob"):
        workspace.render_blueprint(cfg)


def test_only_h4d_needs_rdma():
    """`rdma` gates the second vNIC and the FI_OFI_RXM_* tuning (#216).

    h3 and c2d have no IRDMA device, so that fabric tuning is inert there — which is
    the whole reason the flag exists rather than applying the recipe everywhere.
    """
    assert machines.GCP_FAMILIES["h4d"]["rdma"] is True
    assert machines.GCP_FAMILIES["h3"]["rdma"] is False
    assert machines.GCP_FAMILIES["c2d"]["rdma"] is False


def test_intel_family_does_not_claim_the_amd_march():
    """h3 is Intel: the znver3 build SIGILLs there (#91).

    x86-64-v3 is legal on both vendors but is NOT the AWS-parity build, so this is a
    compatibility floor, not a claim of FP comparability (#225).
    """
    assert machines.GCP_FAMILIES["h3"]["vendor"] == "intel"
    assert machines.GCP_FAMILIES["h3"]["march"] == "x86-64-v3"
    for amd in ("h4d", "c2d"):
        assert machines.GCP_FAMILIES[amd]["march"] == "znver3", amd
    # AWS builds znver3 too — that parity is the point of the choice.
    assert all(f["march"] == "znver3" for f in machines.AWS_FAMILIES.values())


# --- AWS queues: one source, asserted against the template (#228) ---------- #


def test_aws_template_hardcodes_no_instance_type():
    """The template takes every queue's type as input: machines.py is the only source.

    Before, the two fallback queues were literals in both the template and AWS_QUEUES,
    and the CIME machine file described a third value for all of them (#223/#225/#228).
    """
    import re

    tpl = (tool_root() / "aws/terraform/cesm-hpc/templates/cluster-config.yaml.tftpl").read_text()
    literals = re.findall(r"InstanceType: (?!\$\{)(\S+)", tpl.split("SlurmQueues:", 1)[1])
    assert literals == [], f"compute queues hardcode {literals}"


def test_rendered_aws_queues_are_the_table():
    """The rendered tfvars carry exactly AWS_QUEUES' fixed queues, in order."""
    cfg = registry.normalize_aws("x", {"zone": "xx-north-1b", "compute": "hpc7a.96xlarge"}, prefix="p", profile="")
    queues = workspace.aws_tfvars(cfg, prefix="p")["fallback_queues"]
    assert [(q["name"], q["instance_type"]) for q in queues] == [(q, t) for q, t in machines.AWS_QUEUES.items() if t]


def test_every_aws_queue_type_is_in_the_capability_table():
    """A queue whose type is untabulated could not be sized or priced."""
    for queue, instance_type in machines.AWS_QUEUES.items():
        if instance_type is None:
            continue
        assert instance_type in machines.AWS_FAMILIES, f"{queue}: {instance_type} missing from AWS_FAMILIES"


def test_the_fallback_queues_really_are_smaller():
    """The whole point: they are 96-core, not 192. If this ever equalises, the bug is moot."""
    assert machines.AWS_FAMILIES["hpc7a.48xlarge"]["cores"] == 96
    assert machines.AWS_FAMILIES["hpc6a.48xlarge"]["cores"] == 96
    assert machines.AWS_FAMILIES["hpc7a.96xlarge"]["cores"] == 192
