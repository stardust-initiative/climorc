"""The rendered CIME configs must describe the partition a case is actually bound for.

Before these templates existed, every deployment symlinked the h4d machine definition
regardless of target, so an h3 run needed a hand-written xmlchange (for the 192-vs-88
task count) and a Macros.make edit (for the AMD -march that SIGILLs on Intel). Both
manual steps were required on every h3 run, and both
existed only as prose in the runbook. See #224/#225.
"""

import re
import xml.dom.minidom as minidom

import pytest
from jinja2 import Template

from climorc import registry, workspace
from climorc.utils.paths import tool_root

TEMPLATES = tool_root() / "shared" / "ansible" / "roles" / "cesm-cime-config" / "templates"
NAMES = ("config_machines.xml", "config_compilers.xml", "config_batch.xml")


#: config_machines.xml is the one CIME file that differs per cloud, so it lives beside
#: GCP's playbooks; the other two are cloud-agnostic and stay in the shared role (#228).
GCP_TEMPLATES = tool_root() / "gcp" / "ansible" / "templates" / "cime"


def _template_path(name: str):
    cloud_specific = GCP_TEMPLATES / f"{name}.j2"
    return cloud_specific if cloud_specific.is_file() else TEMPLATES / f"{name}.j2"


def render(name: str, alias: str = "euw4", **entry) -> str:
    cfg = registry.normalize_gcp(alias, {"zone": "europe-west4-b", **entry}, prefix="acme", project="acme-cloud")
    tmpl = Template(_template_path(name).read_text(), keep_trailing_newline=True)
    # The role supplies mach_base; these templates deliberately name no cloud themselves.
    return tmpl.render(cluster_partitions=workspace._partition_vars(cfg), mach_base="gcp-cluster-toolkit")


def stanzas(xml: str, tag: str) -> list[str]:
    return re.findall(rf'<{tag} MACH="([^"]+)"', xml)


@pytest.mark.parametrize("name", NAMES)
def test_rendered_output_is_well_formed_xml(name):
    minidom.parseString(render(name))


@pytest.mark.parametrize("name", NAMES)
def test_cime_placeholders_survive_jinja(name):
    """CIME has its own {{ }} syntax that must reach the XML verbatim.

    Jinja will happily evaluate `{{ total_tasks }}` to an empty string, turning the
    mpirun line into `-np ` and breaking every job. The templates guard CIME's
    placeholders with {% raw %}; this is the regression test for that.
    """
    out = render(name)
    # Nothing unresolved may survive except CIME's own placeholders.
    assert "{{" not in out.replace("{{ total_tasks }}", "").replace("{{ thread_count }}", "")
    if name == "config_machines.xml":
        # The mpirun line is where an eaten placeholder would silently produce `-np `.
        assert "-np {{ total_tasks }}" in out


@pytest.mark.parametrize("name,tag", [("config_machines.xml", "machine"), ("config_compilers.xml", "compiler")])
def test_default_partition_keeps_the_bare_machine_name(name, tag):
    """Existing cases have MACH baked into env_*.xml; renaming it would orphan them."""
    names = stanzas(render(name), tag)
    assert "gcp-cluster-toolkit" in names
    assert "gcp-cluster-toolkit-h3" in names
    assert "gcp-cluster-toolkit-c2d" in names
    # h4d is the default, so it must NOT also appear suffixed.
    assert "gcp-cluster-toolkit-h4d" not in names


def test_each_machine_declares_its_own_partitions_cores():
    out = render("config_machines.xml")
    for mach, expected in [
        ("gcp-cluster-toolkit", 192),
        ("gcp-cluster-toolkit-h3", 88),
        ("gcp-cluster-toolkit-c2d", 56),
    ]:
        body = re.search(rf'<machine MACH="{re.escape(mach)}">(.*?)</machine>', out, re.S).group(1)
        assert f"<MAX_TASKS_PER_NODE>{expected}</MAX_TASKS_PER_NODE>" in body, mach
        assert f"<MAX_MPITASKS_PER_NODE>{expected}</MAX_MPITASKS_PER_NODE>" in body, mach


def test_intel_partition_gets_a_march_it_can_execute():
    """The whole point: znver3 is an AMD target and SIGILLs on h3 (#91)."""
    out = render("config_compilers.xml")
    for mach, march in [
        ("gcp-cluster-toolkit", "znver3"),
        ("gcp-cluster-toolkit-h3", "x86-64-v3"),
        ("gcp-cluster-toolkit-c2d", "znver3"),
    ]:
        body = re.search(rf'<compiler MACH="{re.escape(mach)}"[^>]*>(.*?)</compiler>', out, re.S).group(1)
        body = re.sub(r"<!--.*?-->", "", body, flags=re.S)  # comments discuss other targets
        assert re.search(rf"<append>\s*-march={re.escape(march)}\b", body), mach


def test_only_amd_partitions_claim_aws_fp_parity():
    """A comment that is true for h4d is misleading on h3, which cannot run znver3."""
    out = render("config_compilers.xml")
    h3 = re.search(r'<compiler MACH="gcp-cluster-toolkit-h3"[^>]*>(.*?)</compiler>', out, re.S).group(1)
    default = re.search(r'<compiler MACH="gcp-cluster-toolkit"[^>]*>(.*?)</compiler>', out, re.S).group(1)
    assert "NOT the AWS-parity build" in h3
    assert "EXACT target uarch" not in h3
    assert "EXACT target uarch" in default


def test_each_batch_block_defaults_to_its_own_queue():
    """This is what lets a partition-specific machine submit without an xmlchange."""
    out = render("config_batch.xml")
    for mach, want in [
        ("gcp-cluster-toolkit", "h4d"),
        ("gcp-cluster-toolkit-h3", "h3"),
        ("gcp-cluster-toolkit-c2d", "c2d"),
    ]:
        body = re.search(rf'<batch_system MACH="{re.escape(mach)}"[^>]*>(.*?)</batch_system>', out, re.S).group(1)
        default = re.search(r'<queue [^>]*default="true"[^>]*>([a-z0-9]+)</queue>', body).group(1)
        assert default == want, (mach, default)


def test_a_queue_is_never_advertised_for_a_partition_the_cluster_lacks():
    """usc1 has only h4d; offering c2d there fails at submit with an invalid partition."""
    out = render("config_batch.xml", alias="usc1", shape="h4d")
    assert re.findall(r"<queue [^>]*>([a-z0-9]+)</queue>", out) == ["h4d", "h4d"]
    assert stanzas(out, "batch_system") == ["gcp-cluster-toolkit", "gcp-cluster-toolkit-cesm22"]


# --- #216: the h4d hybrid recipe, split by what actually ports ---------------


def test_pinning_and_cpus_per_task_apply_to_every_partition():
    """Parts A and C of #216 are hardware-agnostic, so every partition gets them.

    A is rank/thread -> core mapping; C is Slurm cpuset accounting. Neither mentions
    RDMA or a machine family, and C is the half #216 identifies as gating the win.
    """
    machines_xml = render("config_machines.xml")
    for mach in ("gcp-cluster-toolkit", "gcp-cluster-toolkit-h3", "gcp-cluster-toolkit-c2d"):
        body = re.search(rf'<machine MACH="{re.escape(mach)}">(.*?)</machine>', machines_xml, re.S).group(1)
        assert '<env name="I_MPI_PIN_DOMAIN">omp</env>' in body, mach
        assert '<env name="OMP_PROC_BIND">close</env>' in body, mach
        assert '<env name="OMP_PLACES">cores</env>' in body, mach

    batch_xml = render("config_batch.xml")
    blocks = re.findall(r"<batch_system MACH=.*?</batch_system>", batch_xml, re.S)
    assert blocks
    for block in blocks:
        assert "--cpus-per-task={{ thread_count }}" in block


def test_rxm_fabric_tuning_is_emitted_only_for_rdma_partitions():
    """Part B tunes libfabric's ofi_rxm provider, which is only in play under
    verbs;ofi_rxm -- a stack cesm-mpirun exports only when an IRDMA device exists.
    h3 and c2d have none, so shipping it there would be inert noise (#216)."""
    out = render("config_machines.xml")
    for mach, want in [
        ("gcp-cluster-toolkit", True),
        ("gcp-cluster-toolkit-h3", False),
        ("gcp-cluster-toolkit-c2d", False),
    ]:
        body = re.search(rf'<machine MACH="{re.escape(mach)}">(.*?)</machine>', out, re.S).group(1)
        assert ("FI_OFI_RXM_SAR_LIMIT" in body) is want, mach
        assert ("FI_OFI_RXM_COMP_PER_PROGRESS" in body) is want, mach


def test_the_matched_pair_never_ships_apart():
    """I_MPI_PIN_DOMAIN=omp without --cpus-per-task is WORSE than neither.

    The domain is sized to OMP_NUM_THREADS but the cpuset is sized to the task count,
    so rank domains wrap and collide (rank 48 onto rank 0). #216 calls these a matched
    pair; this is the guard that they cannot be shipped independently.
    """
    has_omp = '<env name="I_MPI_PIN_DOMAIN">omp</env>' in render("config_machines.xml")
    has_cpt = "--cpus-per-task={{ thread_count }}" in render("config_batch.xml")
    assert has_omp == has_cpt, "I_MPI_PIN_DOMAIN=omp and --cpus-per-task must ship together"
