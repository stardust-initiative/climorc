"""AWS CIME templates: one machine stanza per Slurm queue, with its real core count.

ParallelCluster defines three queues; the hand-written `config_machines.xml` described
192 ranks per node for all of them, while two run on 96-core hardware. That is the
#223/#225 failure on AWS (#228). These tests pin the fix, and pin the two properties
that make it safe to land: the default stanza is functionally unchanged, and the GCP
render is untouched.
"""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader

from climorc import machines, workspace
from climorc.config import settings

REPO = Path(__file__).resolve().parents[1]
SHARED = REPO / "shared/ansible/roles/cesm-cime-config/templates"
AWS_TEMPLATES = REPO / "aws/ansible/templates/cime"
GCP_TEMPLATES = REPO / "gcp/ansible/templates/cime"
COMMITTED = REPO / "aws/terraform/cesm-hpc/configs/config_machines.xml"


def _env(path=SHARED):
    return Environment(loader=FileSystemLoader(str(path)), keep_trailing_newline=True)


def _aws_parts():
    return workspace._aws_partition_vars(settings.aws.cluster_configs["delta"])


def _render(name, parts=None, mach_base="aws-pcluster", path=None):
    """Render a template. Cloud-specific ones live in that cloud's tree, not the role."""
    return _env(path or SHARED).get_template(name).render(cluster_partitions=parts or _aws_parts(), mach_base=mach_base)


def _stanza(xml_text, mach):
    for m in ET.fromstring(xml_text).findall("machine"):
        if m.get("MACH") == mach:
            return m
    raise AssertionError(f"no stanza {mach}")


def _leaves(el, prefix=""):
    out = {}
    for child in el:
        key = prefix + child.tag
        tag = child.get("name") or child.get("mpilib")
        if tag:
            key += f"[{tag}]"
        if len(child):
            out.update(_leaves(child, key + "/"))
        else:
            out[key] = (child.text or "").strip()
    return out


# --- the fix ---------------------------------------------------------------- #


def test_one_stanza_per_queue_with_its_own_core_count():
    out = _render("config_machines.xml.j2", path=AWS_TEMPLATES)
    names = re.findall(r'<machine MACH="([^"]+)"', out)
    cores = re.findall(r"<MAX_MPITASKS_PER_NODE>(\d+)<", out)
    # strict=True: one core count per stanza, or the template has lost a value.
    got = dict(zip(names, cores, strict=True))
    assert got["aws-pcluster"] == "192"
    assert got["aws-pcluster-hpc7a-48xl"] == "96"
    assert got["aws-pcluster-hpc6a-48xl"] == "96"


def test_the_48xl_queues_are_not_told_they_have_192_ranks():
    """The defect, stated directly: a 96-core node must never advertise 192."""
    out = _render("config_machines.xml.j2", path=AWS_TEMPLATES)
    for mach in ("aws-pcluster-hpc7a-48xl", "aws-pcluster-hpc6a-48xl"):
        s = _stanza(out, mach)
        assert s.find("MAX_MPITASKS_PER_NODE").text == "96"
        assert s.find("MAX_TASKS_PER_NODE").text == "96"


def test_cesm22_stanzas_get_the_same_treatment():
    out = _render("config_machines.xml.j2", path=AWS_TEMPLATES)
    assert _stanza(out, "aws-pcluster-cesm22-hpc6a-48xl").find("MAX_MPITASKS_PER_NODE").text == "96"
    assert _stanza(out, "aws-pcluster-cesm22").find("MAX_MPITASKS_PER_NODE").text == "192"


def test_every_queue_core_count_comes_from_the_capability_table():
    for p in _aws_parts():
        assert p["cores"] == machines.AWS_FAMILIES[p["machine_type"]]["cores"]


# --- safe to land ------------------------------------------------------------ #


def test_default_stanza_is_functionally_identical_to_the_committed_file():
    """Only the human-readable DESC may differ; every functional value must match.

    Cases already built on this cluster have MACH=aws-pcluster baked into their
    env_*.xml, so the default stanza changing behaviour would break them.
    """
    committed = _leaves(_stanza(COMMITTED.read_text(), "aws-pcluster"))
    rendered = _leaves(_stanza(_render("config_machines.xml.j2", path=AWS_TEMPLATES), "aws-pcluster"))
    assert set(committed) == set(rendered), "the set of settings changed"
    differing = {k for k in committed if committed[k] != rendered[k]}
    assert differing <= {"DESC"}, f"functional values changed: {differing}"


def test_the_default_queue_keeps_the_bare_machine_name():
    out = _render("config_machines.xml.j2", path=AWS_TEMPLATES)
    assert '<machine MACH="aws-pcluster">' in out


def test_cime_placeholders_survive_jinja():
    """Jinja would evaluate CIME's own placeholder to empty, leaving `-np` with no rank
    count — an MPI failure that reads as a fabric fault (#228)."""
    out = _render("config_machines.xml.j2", path=AWS_TEMPLATES)
    assert out.count("-np {{ total_tasks }}") == 12
    assert not re.search(r"-np\s*</arg>", out)


def test_rendered_aws_machines_is_valid_xml():
    ET.fromstring(_render("config_machines.xml.j2", path=AWS_TEMPLATES))


@pytest.mark.parametrize("name", ["config_batch.xml.j2", "config_compilers.xml.j2"])
def test_aws_wrappers_attach_stanzas_to_the_aws_machine_name(name):
    out = _render(name)
    assert 'MACH="aws-pcluster' in out
    assert "gcp-cluster-toolkit" not in out


def test_aws_templates_do_not_carry_gcp_fabric_assumptions():
    """#228: do not copy the GCP templates — cesm-mpirun and ofi_rxm are wrong for EFA.

    Checked against the parsed stanzas, not the raw text: the file's header *mentions*
    both by name to explain why they are absent, and a substring check on the whole
    file would fail on its own documentation.
    """
    root = ET.fromstring(_render("config_machines.xml.j2", path=AWS_TEMPLATES))
    for m in root.findall("machine"):
        execs = [e.text for e in m.findall("mpirun/executable")]
        assert execs and all(e == "mpirun" for e in execs), f"{m.get('MACH')}: {execs}"
        envs = {e.get("name") for e in m.findall("environment_variables/env")}
        assert not any(n.startswith("FI_OFI_RXM") for n in envs), f"{m.get('MACH')} has ofi_rxm tuning"
        assert "FI_PROVIDER" in envs and m.find("environment_variables/env[@name='FI_PROVIDER']").text == "efa"


def test_gcp_render_is_byte_identical_to_before_the_mach_base_change(tmp_path):
    """Every GCP cluster renders from these templates; parameterising the machine
    name must not move a single byte of their output."""
    import subprocess

    old = tmp_path / "old"
    old.mkdir()
    head = "HEAD:shared/ansible/roles/cesm-cime-config/templates"
    for f in ("config_batch.xml.j2", "config_compilers.xml.j2", "config_machines.xml.j2"):
        r = subprocess.run(["git", "show", f"{head}/{f}"], cwd=REPO, capture_output=True, text=True)
        if r.returncode != 0:
            pytest.skip(f"{f} no longer at the old path in HEAD")
        if "mach_base" in r.stdout:
            pytest.skip("HEAD already carries the parameterised templates")
        (old / f).write_text(r.stdout)

    parts = workspace._partition_vars(settings.gcp.cluster_configs["alpha"])
    # Shared two from the role, machines from GCP's own tree -- same output either way.
    sources = {
        "config_batch.xml.j2": SHARED,
        "config_compilers.xml.j2": SHARED,
        "config_machines.xml.j2": GCP_TEMPLATES,
    }
    for f, where in sources.items():
        new = _env(where).get_template(f).render(cluster_partitions=parts, mach_base="gcp-cluster-toolkit")
        was = _env(old).get_template(f).render(cluster_partitions=parts)
        assert new == was, f"{f} render changed for GCP"


# --- the wiring that switches AWS onto the rendered path --------------------- #


def test_aws_group_vars_emit_cluster_partitions_and_point_at_aws_templates():
    gv = workspace._aws_group_vars(settings.aws.cluster_configs["delta"])
    assert [p["name"] for p in gv["cluster_partitions"]] == ["production", "hpc7a-48xl", "hpc6a-48xl"]
    assert gv["mach_base"] == "aws-pcluster"
    assert gv["cime_machines_template"].endswith("templates/cime/config_machines.xml.j2")


def test_gcp_group_vars_point_at_gcp_templates():
    """Neither cloud relies on the role's fallback; each names its own."""
    gv = workspace._gcp_group_vars(settings.gcp.cluster_configs["alpha"])
    assert gv["mach_base"] == "gcp-cluster-toolkit"
    assert gv["cime_machines_template"].endswith("templates/cime/config_machines.xml.j2")


def test_the_shared_role_holds_only_cloud_agnostic_templates():
    """config_machines.xml is the one CIME file that genuinely differs per cloud, so it
    belongs beside each cloud's playbooks -- not in a role named `shared`."""
    shared = {p.name for p in SHARED.glob("*.j2")}
    assert shared == {"config_batch.xml.j2", "config_compilers.xml.j2"}, shared
    assert (AWS_TEMPLATES / "config_machines.xml.j2").is_file()
    assert (GCP_TEMPLATES / "config_machines.xml.j2").is_file()
    for f in shared:
        assert "gcp-cluster-toolkit" not in (SHARED / f).read_text()
        assert "aws-pcluster" not in (SHARED / f).read_text()


def test_emitting_cluster_partitions_is_what_brings_cpus_per_task_to_aws():
    """#216 part C rides along: --cpus-per-task is in the rendered batch template only,
    and AWS reached the role's copy: branch purely by emitting no cluster_partitions."""
    assert "--cpus-per-task" not in (REPO / "aws/terraform/cesm-hpc/configs/config_batch.xml").read_text()
    assert "--cpus-per-task" in _render("config_batch.xml.j2")
