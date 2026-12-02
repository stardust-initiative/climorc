"""The capability table is the single source; nothing may disagree with it."""

import yaml

from climorc import machines, registry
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


def test_blueprint_literals_match_the_capability_table():
    """Every machine/disk/bandwidth literal in a shape template must match the table.

    These lived in the templates in triplicate before the table existed; this is the
    guard that stops them drifting back apart (#224).
    """
    for template in ("multi.yaml", "h4d.yaml"):
        v = yaml.safe_load((BLUEPRINTS / template).read_text())["vars"]
        for part, fam in machines.GCP_FAMILIES.items():
            if f"{part}_machine_type" not in v:
                continue  # this shape has no such partition
            assert v[f"{part}_machine_type"] == fam["machine_type"], (template, part)
            assert v[f"{part}_disk_type"] == fam["disk_type"], (template, part)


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


def test_aws_queue_list_matches_the_parallelcluster_template():
    """AWS_QUEUES and cluster-config.yaml.tftpl must name the same queues.

    They disagreed before: the template defined three, the CIME machine file described
    one, and every job on a 48xl queue was told it had 192 ranks per node on 96-core
    hardware (#223/#225, on AWS). Pinning the two together is what stops that returning.
    """
    import re

    tpl = (tool_root() / "aws/terraform/cesm-hpc/templates/cluster-config.yaml.tftpl").read_text()
    # Queue names sit at one indent under SlurmQueues; compute-resource names are deeper.
    in_queues = tpl.split("SlurmQueues:", 1)[1]
    names = re.findall(r"^    - Name: (\S+)", in_queues, re.M)
    assert set(names) == set(machines.AWS_QUEUES), f"template has {names}, table has {list(machines.AWS_QUEUES)}"


def test_aws_fallback_queue_instance_types_match_the_template():
    """The two fixed queues' instance types are hardcoded in both places; keep them equal."""
    tpl = (tool_root() / "aws/terraform/cesm-hpc/templates/cluster-config.yaml.tftpl").read_text()
    for queue, instance_type in machines.AWS_QUEUES.items():
        if instance_type is None:
            continue  # production resolves from the registry's `compute:`
        assert f"InstanceType: {instance_type}" in tpl, f"{queue}: {instance_type} not in the template"


def test_every_aws_queue_type_is_in_the_capability_table():
    """A queue whose type is untabulated would silently price and size as hpc7a.96xlarge."""
    for queue, instance_type in machines.AWS_QUEUES.items():
        if instance_type is None:
            continue
        assert instance_type in machines.AWS_FAMILIES, f"{queue}: {instance_type} missing from AWS_FAMILIES"


def test_the_fallback_queues_really_are_smaller():
    """The whole point: they are 96-core, not 192. If this ever equalises, the bug is moot."""
    assert machines.AWS_FAMILIES["hpc7a.48xlarge"]["cores"] == 96
    assert machines.AWS_FAMILIES["hpc6a.48xlarge"]["cores"] == 96
    assert machines.AWS_FAMILIES["hpc7a.96xlarge"]["cores"] == 192
