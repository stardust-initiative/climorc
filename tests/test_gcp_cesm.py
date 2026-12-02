"""Tests for climorc.gcp.cesm CLI commands."""

import importlib

from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()


# --- suggest-tasks ---


def test_suggest_tasks_default_h4d():
    # euw4 (the default cluster) now defaults to the h4d partition; the AMD
    # -march=znver3 build runs on h4d/c2d, not Intel h3 (#91).
    result = runner.invoke(app, ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17"])
    assert result.exit_code == 0
    assert "GCP Cluster Toolkit" in result.output
    assert "h4d-standard-192" in result.output


def test_suggest_tasks_h3_partition():
    result = runner.invoke(
        app,
        ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17", "--tasks-per-node", "88"],
    )
    assert result.exit_code == 0
    assert "h3-standard-88" in result.output


def test_suggest_tasks_c2d_partition():
    # 56, not 112: c2d-highcpu-112 is 112 vCPUs over 56 physical cores (#223).
    result = runner.invoke(
        app,
        ["gcp", "cesm", "suggest-tasks", "FHIST", "f09_g17", "--tasks-per-node", "56"],
    )
    assert result.exit_code == 0
    assert "c2d-highcpu-112" in result.output


def test_suggest_tasks_partition_flag_sizes_for_that_partition():
    """--partition is the fix for #225: size for the target, not the default.

    Without it the numbers describe the cluster's default partition (h4d, 192),
    which fails at submit with "CPU count per node can not be satisfied" the
    moment the job is actually bound for h3.
    """
    result = runner.invoke(app, ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17", "-p", "h3"])
    assert result.exit_code == 0
    assert "h3-standard-88" in result.output
    assert "88" in result.output


def test_suggest_tasks_rejects_a_partition_the_cluster_lacks(tmp_path, monkeypatch):
    """A derived entry knows its partitions, so asking for a missing one fails fast.

    Only derived entries can be checked: an explicit entry names directories the
    operator maintains and carries no partition list, so climorc must not claim to
    know what partitions it has.
    """
    reg = tmp_path / "clusters.yaml"
    reg.write_text(
        "prefix: acme\n"
        "gcp:\n"
        "  project: acme-cloud\n"
        "  default_cluster: usc1\n"
        "  clusters:\n"
        "    usc1:\n"
        "      zone: us-central1-b\n"
        "      shape: h4d\n"
    )
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(reg))
    import climorc.config as climorc_config

    importlib.reload(climorc_config)
    try:
        result = runner.invoke(app, ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17", "-c", "usc1", "-p", "h3"])
        assert result.exit_code != 0
        # h4d is the only partition of that shape, and the error should say so.
        assert "h3" in str(result.output) + str(result.exception)
    finally:
        monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
        importlib.reload(climorc_config)


def test_suggest_tasks_with_nodes():
    result = runner.invoke(
        app,
        ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17", "--nodes", "8"],
    )
    assert result.exit_code == 0
    assert "8 node" in result.output


def test_suggest_tasks_with_cluster_flag():
    """--cluster euw4 should work and use h4d defaults."""
    result = runner.invoke(
        app,
        ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17", "--cluster", "euw4"],
    )
    assert result.exit_code == 0
    assert "h4d-standard-192" in result.output


def test_suggest_tasks_with_usc1_cluster_flag():
    """--cluster usc1 should work and use h4d defaults."""
    result = runner.invoke(
        app,
        ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17", "--cluster", "usc1"],
    )
    assert result.exit_code == 0
    assert "h4d-standard-192" in result.output


def test_suggest_tasks_distinguishes_families_with_same_core_count(monkeypatch):
    from climorc.gcp import cesm

    for family, expected in (("h4d", "h4d-standard-192"), ("c4d", "c4d-highcpu-384")):
        monkeypatch.setattr(
            cesm,
            "get_cluster_config",
            lambda _, f=family: {
                "alias": "test",
                "partitions": ["h4d", "c4d"],
                "default_partition": f,
                "tasks_per_node": 192,
            },
        )
        result = runner.invoke(app, ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17"])
        assert result.exit_code == 0
        assert expected in result.output


def test_suggest_tasks_ambiguous_core_override_is_custom(monkeypatch):
    from climorc.gcp import cesm

    monkeypatch.setattr(
        cesm,
        "get_cluster_config",
        lambda _: {
            "alias": "test",
            "default_partition": "h3",
            "tasks_per_node": 88,
        },
    )
    result = runner.invoke(app, ["gcp", "cesm", "suggest-tasks", "B1850", "f19_g17", "--tasks-per-node", "192"])
    assert result.exit_code == 0
    assert "Machine: custom" in result.output
