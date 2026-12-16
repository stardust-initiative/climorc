"""Tests for climorc.sync bucket sync CLI commands."""

import subprocess
from unittest.mock import patch

from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()


def test_list_shows_all_jobs():
    result = runner.invoke(app, ["bucket-sync", "list"])
    assert result.exit_code == 0
    assert "aws-xxn1b-prod" in result.output
    assert "aws-xxn1b-dev" in result.output
    assert "gcp-xxe1b-prod" in result.output
    assert "gcp-xxe1b-dev" in result.output
    assert "gcp-xxw1b-dev" in result.output


def test_run_unknown_job():
    with patch("climorc.sync.check_gcp_authentication"):
        result = runner.invoke(app, ["bucket-sync", "run", "nonexistent"])
    assert result.exit_code == 1
    assert "Unknown sync job" in result.output


@patch("climorc.sync._trigger_sync")
@patch("climorc.sync.check_gcp_authentication")
def test_run_triggers_sync(mock_auth, mock_trigger):
    result = runner.invoke(app, ["bucket-sync", "run", "aws-xxn1b-prod"])
    assert result.exit_code == 0
    assert "Sync triggered successfully" in result.output
    mock_trigger.assert_called_once()


@patch("climorc.sync._monitor_sync")
@patch("climorc.sync._trigger_sync")
@patch("climorc.sync._has_active_operation", return_value=False)
@patch("climorc.sync.check_gcp_authentication")
def test_run_with_monitor(mock_auth, mock_active, mock_trigger, mock_monitor):
    result = runner.invoke(app, ["bucket-sync", "run", "aws-xxn1b-prod", "-m"])
    assert result.exit_code == 0
    mock_trigger.assert_called_once()
    mock_monitor.assert_called_once()


@patch("climorc.sync._monitor_sync")
@patch("climorc.sync._has_active_operation", return_value=True)
@patch("climorc.sync.check_gcp_authentication")
def test_run_monitor_active_operation(mock_auth, mock_active, mock_monitor):
    result = runner.invoke(app, ["bucket-sync", "run", "aws-xxn1b-prod", "-m"])
    assert result.exit_code == 0
    assert "Active sync found" in result.output
    mock_monitor.assert_called_once()


# ---------------------------------------------------------------------------
# Diagnosing a failed run (issue #205)
#
# Storage Transfer answers a request for a *non-existent* job with a
# permission-flavoured 403 (USER_PROJECT_DENIED) pointing at IAM, not a 404 -- which
# sends debugging after serviceusage roles when the job was simply recreated under a
# different name.
# ---------------------------------------------------------------------------


def _fail(*_a, **_k):
    raise subprocess.CalledProcessError(1, "gcloud")


@patch("climorc.sync._live_job_names", return_value=["transferJobs/myorg-gcp-xxe1b-prod"])
@patch("climorc.sync._trigger_sync", side_effect=_fail)
@patch("climorc.sync.check_gcp_authentication")
def test_run_failure_names_the_missing_job(mock_auth, mock_trigger, mock_live):
    """The job is absent while listing works => say so, and show what does exist."""
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-xxw1b-dev"])
    assert result.exit_code == 1
    assert "does not exist" in result.output
    assert "red herring" in result.output
    # The jobs that do exist are listed, so the real name is discoverable.
    assert "transferJobs/myorg-gcp-xxe1b-prod" in result.output
    # And the remedy, not just the diagnosis: one command that works from wherever the
    # user is standing (the root is rendered with the registry path filled in).
    assert "climorc tf apply bucket-sync" in result.output


@patch("climorc.sync._live_job_names", return_value=None)
@patch("climorc.sync._trigger_sync", side_effect=_fail)
@patch("climorc.sync.check_gcp_authentication")
def test_run_failure_when_listing_also_fails_blames_credentials(mock_auth, mock_trigger, mock_live):
    """Listing failing too is the one case where the IAM/project story is real."""
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-xxw1b-dev"])
    assert result.exit_code == 1
    assert "credentials" in result.output
    assert "does not exist" not in result.output


@patch("climorc.sync._live_job_names", return_value=["transferJobs/myorg-gcp-xxw1b-dev"])
@patch("climorc.sync._trigger_sync", side_effect=_fail)
@patch("climorc.sync.check_gcp_authentication")
def test_run_failure_of_an_existing_job_is_not_explained_away(mock_auth, mock_trigger, mock_live):
    """A job that does exist failed for some other reason — do not claim it is missing."""
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-xxw1b-dev"])
    assert result.exit_code == 1
    assert "does not exist" not in result.output


@patch("climorc.sync.check_gcp_authentication")
def test_run_without_a_project_fails_clearly(mock_auth, monkeypatch):
    # Patch the settings object *this module* bound at import: a registry test may
    # have reloaded climorc.config, leaving config.settings a different instance.
    import climorc.sync

    monkeypatch.setattr(climorc.sync.settings.sync, "gcp_project", "")
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-xxw1b-dev"])
    assert result.exit_code == 1
    assert "no GCP project configured" in result.output


# --- list --check ---


@patch("climorc.sync._live_job_names", return_value=["transferJobs/myorg-gcp-xxw1b-dev"])
@patch("climorc.sync.check_gcp_authentication")
def test_list_check_marks_missing_jobs(mock_auth, mock_live):
    """Catch registry/live drift before a run fails with the misleading error."""
    result = runner.invoke(app, ["bucket-sync", "list", "--check"])
    assert result.exit_code == 0
    assert "✓ exists" in result.output
    assert "✗ not in GCP" in result.output
    assert "do not exist in project" in result.output


@patch("climorc.sync._live_job_names")
def test_list_without_check_makes_no_gcp_calls(mock_live):
    """`list` stays offline by default — it reads the registry."""
    result = runner.invoke(app, ["bucket-sync", "list"])
    assert result.exit_code == 0
    mock_live.assert_not_called()


class TestEditRegistry:
    """`bucket-sync init` and `job add/remove` write bucket-sync.yaml for the operator."""

    def _run(self, runner, cli_app, *args):
        return runner.invoke(cli_app, ["bucket-sync", *args])

    def test_init_then_add_cluster_and_remove(self, runner, cli_app, tmp_path, monkeypatch):
        import yaml

        path = tmp_path / "bucket-sync.yaml"
        monkeypatch.setenv("CLIMORC_BUCKET_SYNC_FILE", str(path))
        r = self._run(runner, cli_app, "init", "--sink", "{prefix}-sink", "--project", "proj")
        assert r.exit_code == 0, r.output
        r = self._run(runner, cli_app, "job", "add", "alpha")
        assert r.exit_code == 0, r.output
        r = self._run(runner, cli_app, "job", "add", "delta", "--dest-bucket", "other", "--minute", "7")
        assert r.exit_code == 0, r.output
        doc = yaml.safe_load(path.read_text())
        assert doc["dest_bucket"] == "{prefix}-sink" and doc["start_hour"] == 2
        gcp = next(j for n, j in doc["jobs"].items() if n.startswith("gcp-"))
        aws = next(j for n, j in doc["jobs"].items() if n.startswith("aws-"))
        assert gcp["cloud"] == "gcs" and "dest_bucket" not in gcp and "minute" not in gcp
        assert aws["cloud"] == "aws" and aws["dest_bucket"] == "other" and aws["minute"] == 7

        # Re-running init keeps the jobs; a duplicate add is refused.
        assert self._run(runner, cli_app, "init", "--sink", "s2", "--project", "proj").exit_code == 0
        assert len(yaml.safe_load(path.read_text())["jobs"]) == 2
        assert self._run(runner, cli_app, "job", "add", "alpha").exit_code != 0

        name = next(iter(yaml.safe_load(path.read_text())["jobs"]))
        assert self._run(runner, cli_app, "job", "remove", name).exit_code == 0
        assert name not in yaml.safe_load(path.read_text())["jobs"]

    @staticmethod
    def _plain(output: str) -> str:
        """The error text without colour codes, box borders or terminal-width wrapping."""
        import re

        return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())

    def test_add_needs_a_sink_and_a_known_cluster(self, runner, cli_app, tmp_path, monkeypatch):
        monkeypatch.setenv("CLIMORC_BUCKET_SYNC_FILE", str(tmp_path / "bucket-sync.yaml"))
        assert "init --sink" in self._plain(self._run(runner, cli_app, "job", "add", "alpha").output)
        self._run(runner, cli_app, "init", "--sink", "s", "--project", "p")
        assert "no cluster 'nope'" in self._plain(self._run(runner, cli_app, "job", "add", "nope").output)
