"""climorc ships working CESM configs; an org overrides them without forking.

The boundary that matters for the OSS split: Slurm timeouts and partition topology are
climorc's (they are true for any workload on the cluster), while compiler flags and MPI
affinity are the org's (change the model or the MPI and the values change). This is the
hook for the second half — see the discussion on #225.
"""

from pathlib import Path

from climorc.common.lifecycle import ansible_playbook_cmd
from climorc.utils import paths


def test_no_org_dir_means_climorc_own_templates(tmp_path, monkeypatch):
    """The normal case. A missing directory is not a misconfiguration."""
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    assert paths.org_cesm_templates_dir() is None
    argv = ansible_playbook_cmd(Path("/inv.yml"))
    assert "cime_templates_dir" not in " ".join(argv)


def test_an_org_dir_is_passed_to_the_role(tmp_path, monkeypatch):
    (tmp_path / paths.ORG_CESM_TEMPLATES).mkdir()
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    assert paths.org_cesm_templates_dir() == tmp_path / paths.ORG_CESM_TEMPLATES
    argv = ansible_playbook_cmd(Path("/inv.yml"))
    assert "-e" in argv
    assert f"cime_templates_dir={tmp_path / paths.ORG_CESM_TEMPLATES}" in argv


def test_the_override_is_an_extra_var_not_a_committed_inventory_value(tmp_path, monkeypatch):
    """The path is absolute and machine-specific.

    Writing it into a rendered inventory would make that inventory unportable and
    break the render-matches-repo comparison, so it travels as an extra-var.
    """
    (tmp_path / paths.ORG_CESM_TEMPLATES).mkdir()
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    argv = ansible_playbook_cmd(Path("/inv.yml"))
    assert argv[argv.index("-e") + 1].startswith("cime_templates_dir=/")


def test_org_overrides_resolve_differently_from_the_registry(tmp_path, monkeypatch):
    """CESM configs fall back to climorc's; the registry deliberately does not.

    Falling back on a registry would answer a misconfigured CLIMORC_HOME with somebody
    else's clusters. Falling back on CESM configs is the whole point: climorc stays
    runnable standalone.
    """
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    # Registry search collapses to the named root alone...
    assert paths.config_search_path() == (tmp_path.resolve(),)
    # ...while a missing org template dir simply yields None, leaving climorc's in play.
    assert paths.org_cesm_templates_dir() is None
