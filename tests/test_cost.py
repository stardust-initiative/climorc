"""Tests for climorc.cost — native per-job backfill (parsing, records, CLI)."""

import json
from unittest.mock import patch

from typer.testing import CliRunner

from climorc import cost
from climorc.app import app

runner = CliRunner()


# ---------------------------------------------------------------------------
# Pure parsing / record building
# ---------------------------------------------------------------------------


def test_parse_elapsed_variants():
    assert cost.parse_elapsed("00:01:00") == 60
    assert cost.parse_elapsed("01:00:00") == 3600
    assert cost.parse_elapsed("1-00:00:00") == 86400
    assert cost.parse_elapsed("2-01:01:01") == 2 * 86400 + 3661
    assert cost.parse_elapsed("") == 0
    assert cost.parse_elapsed("30") == 30


SACCT = "\n".join(
    [
        "1001|cesm-run|h4d|2|384|01:00:00|COMPLETED|2026-06-24T10:00:00|2026-06-24T11:00:00|alice",
        "1001.batch|batch|h4d|1|192|01:00:00|COMPLETED|s|e|alice",
        "1002|cesm-run|c2d|1|112|00:30:00|COMPLETED|2026-06-24T12:00:00|2026-06-24T12:30:00|bob",
    ]
)


def test_parse_sacct_drops_steps():
    rows = cost.parse_sacct(SACCT)
    assert [r["jobid"] for r in rows] == ["1001", "1002"]
    assert rows[0]["partition"] == "h4d"
    assert rows[0]["user"] == "alice"


def test_instance_for_partition():
    assert cost.instance_for_partition("gcp", "h4d") == "h4d-standard-192"
    # AWS queues are each cluster's own `partitions:`, so they resolve per cluster.
    assert cost.instance_for_partition("aws", "production", "cesm-xxn1b-prod") == "hpc7a.96xlarge"
    assert cost.instance_for_partition("aws", "hpc6a-48xl", "cesm-xxn1b-prod") == "hpc6a.48xlarge"
    assert cost.instance_for_partition("aws", "hpc7a-96xl", "cesm-xxn1b-dev") == "hpc7a.96xlarge"
    assert cost.instance_for_partition("aws", "production") == "unknown"
    assert cost.instance_for_partition("gcp", "nope") == "unknown"


def test_build_records_computes_node_seconds_unpriced():
    recs = cost.build_records(
        cost.parse_sacct(SACCT), cloud="gcp", cluster="cesm-xxw1b", inserted_at="2026-06-25T00:00:00Z"
    )
    assert len(recs) == 2
    # job 1001: 2 nodes * 3600s = 7200 node-seconds
    assert recs[0].node_seconds == 7200
    assert recs[0].instance_type == "h4d-standard-192"
    assert recs[0].cluster == "cesm-xxw1b"
    # no price fields — v_job_costs prices these
    assert not hasattr(recs[0], "est_cost")


def test_records_to_jsonl_roundtrip():
    recs = cost.build_records(cost.parse_sacct(SACCT), cloud="gcp", cluster="x", inserted_at="t")
    lines = [json.loads(x) for x in cost.records_to_jsonl(recs).splitlines()]
    assert len(lines) == 2
    assert lines[0]["node_seconds"] == 7200
    assert set(lines[0].keys()) >= {"job_id", "cluster", "cloud", "instance_type", "node_seconds"}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_list():
    result = runner.invoke(app, ["cost", "list"])
    assert result.exit_code == 0
    assert "cesm-xxe1b" in result.output


def test_cli_backfill_dry_run_stdin():
    result = runner.invoke(app, ["cost", "backfill", "--cluster", "cesm-xxe1b", "--dry-run"], input=SACCT)
    assert result.exit_code == 0
    assert "2 jobs" in result.output
    assert "nothing written" in result.output.lower()


def test_cli_backfill_infers_cloud_and_inserts_gcp(monkeypatch):
    # gcp_project has no built-in default (account-specific); set it as a user would.
    import climorc.cost

    monkeypatch.setattr(climorc.cost.settings.cost, "gcp_project", "testproj")
    with patch("climorc.cost.bq_insert") as ins:
        result = runner.invoke(app, ["cost", "backfill", "--cluster", "cesm-xxe1b"], input=SACCT)
    assert result.exit_code == 0
    ins.assert_called_once()
    table, jsonl = ins.call_args.args
    assert table == "testproj:cost_monitoring.job_costs"
    assert len(jsonl.splitlines()) == 2


def test_cli_backfill_gcp_needs_project_or_table():
    # No built-in gcp_project default and no --gcp-table → clear error, not a
    # malformed ':cost_monitoring.job_costs' table id.
    result = runner.invoke(app, ["cost", "backfill", "--cluster", "cesm-xxe1b"], input=SACCT)
    assert result.exit_code != 0
    assert "CLIMORC_COST_GCP_PROJECT" in result.output or "--gcp-table" in result.output


def test_cli_backfill_aws_needs_s3_uri():
    result = runner.invoke(app, ["cost", "backfill", "--cluster", "cesm-xxn1b-prod"], input=SACCT)
    assert result.exit_code != 0


def test_cli_backfill_unknown_cluster_needs_cloud():
    result = runner.invoke(app, ["cost", "backfill", "--cluster", "mystery", "--dry-run"], input=SACCT)
    assert result.exit_code != 0


# --- cost reads derived fields, so it must read expanded configs ----------- #


def test_cluster_map_works_for_short_form_entries(tmp_path, monkeypatch):
    """`cluster_name` and `region` are DERIVED, so a short-form entry has neither.

    CostSettings.clusters read the raw registry entry, so `climorc cost list` raised
    KeyError('region') against any derived cluster — which is every real registry. It
    looked fine only because the suite pinned itself to a clusters.yaml.example still
    written in the legacy explicit schema.
    """
    import importlib

    import yaml as _yaml

    import climorc.config as cfgmod

    registry_doc = {
        "prefix": "acme",
        "gcp": {
            "project": "proj",
            "default_cluster": "alpha",
            "clusters": {"alpha": {"zone": "xx-west1-b", "partitions": {"h4d": {"default": True}}}},
        },
        "aws": {
            "default_cluster": "delta",
            "clusters": {"delta": {"zone": "xx-north-1b", "compute": "hpc7a.96xlarge"}},
        },
    }
    path = tmp_path / "clusters.yaml"
    path.write_text(_yaml.safe_dump(registry_doc))
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    monkeypatch.setenv("CLIMORC_PREFIX", "acme")
    importlib.reload(cfgmod)
    try:
        mapping = cfgmod.settings.cost.clusters
        assert mapping["cesm-xxw1b"] == {"cloud": "gcp", "region": "xx-west1"}
        assert mapping["cesm-xxn1b-prod"]["region"] == "xx-north-1"
    finally:
        monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
        importlib.reload(cfgmod)


def test_epilog_env_names_every_partition_of_the_cluster(capsys):
    cost.epilog_env(cluster="cesm-xxn1b-prod")
    out = capsys.readouterr().out
    assert "COST_CLOUD=aws\n" in out
    line = next(ln for ln in out.splitlines() if ln.startswith("COST_PARTITION_INSTANCE="))
    assert line.split("=", 1)[1] == "production=hpc7a.96xlarge,hpc7a-48xl=hpc7a.48xlarge,hpc6a-48xl=hpc6a.48xlarge"
