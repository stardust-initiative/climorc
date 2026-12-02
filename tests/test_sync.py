"""Tests for climorc.sync bucket sync CLI commands."""

import subprocess
from unittest.mock import patch

from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()


def test_list_shows_all_jobs():
    result = runner.invoke(app, ["bucket-sync", "list"])
    assert result.exit_code == 0
    assert "aws-eun1b-prod" in result.output
    assert "aws-eun1b-dev" in result.output
    assert "gcp-usc1b-prod" in result.output
    assert "gcp-usc1b-dev" in result.output
    assert "gcp-euw4b-dev" in result.output


def test_run_unknown_job():
    with patch("climorc.sync.check_gcp_authentication"):
        result = runner.invoke(app, ["bucket-sync", "run", "nonexistent"])
    assert result.exit_code == 1
    assert "Unknown sync job" in result.output


@patch("climorc.sync._trigger_sync")
@patch("climorc.sync.check_gcp_authentication")
def test_run_triggers_sync(mock_auth, mock_trigger):
    result = runner.invoke(app, ["bucket-sync", "run", "aws-eun1b-prod"])
    assert result.exit_code == 0
    assert "Sync triggered successfully" in result.output
    mock_trigger.assert_called_once()


@patch("climorc.sync._monitor_sync")
@patch("climorc.sync._trigger_sync")
@patch("climorc.sync._has_active_operation", return_value=False)
@patch("climorc.sync.check_gcp_authentication")
def test_run_with_monitor(mock_auth, mock_active, mock_trigger, mock_monitor):
    result = runner.invoke(app, ["bucket-sync", "run", "aws-eun1b-prod", "-m"])
    assert result.exit_code == 0
    mock_trigger.assert_called_once()
    mock_monitor.assert_called_once()


@patch("climorc.sync._monitor_sync")
@patch("climorc.sync._has_active_operation", return_value=True)
@patch("climorc.sync.check_gcp_authentication")
def test_run_monitor_active_operation(mock_auth, mock_active, mock_monitor):
    result = runner.invoke(app, ["bucket-sync", "run", "aws-eun1b-prod", "-m"])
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


@patch("climorc.sync._live_job_names", return_value=["transferJobs/myorg-gcp-usc1b-prod"])
@patch("climorc.sync._trigger_sync", side_effect=_fail)
@patch("climorc.sync.check_gcp_authentication")
def test_run_failure_names_the_missing_job(mock_auth, mock_trigger, mock_live):
    """The job is absent while listing works => say so, and show what does exist."""
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-euw4b-dev"])
    assert result.exit_code == 1
    assert "does not exist" in result.output
    assert "red herring" in result.output
    # The jobs that do exist are listed, so the real name is discoverable.
    assert "transferJobs/myorg-gcp-usc1b-prod" in result.output
    # And the remedy, not just the diagnosis. The root is named absolutely, so the
    # command works from wherever the user is standing (the registry may not be there).
    assert "terraform -chdir=" in result.output and "apply" in result.output


@patch("climorc.sync._live_job_names", return_value=None)
@patch("climorc.sync._trigger_sync", side_effect=_fail)
@patch("climorc.sync.check_gcp_authentication")
def test_run_failure_when_listing_also_fails_blames_credentials(mock_auth, mock_trigger, mock_live):
    """Listing failing too is the one case where the IAM/project story is real."""
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-euw4b-dev"])
    assert result.exit_code == 1
    assert "credentials" in result.output
    assert "does not exist" not in result.output


@patch("climorc.sync._live_job_names", return_value=["transferJobs/myorg-gcp-euw4b-dev"])
@patch("climorc.sync._trigger_sync", side_effect=_fail)
@patch("climorc.sync.check_gcp_authentication")
def test_run_failure_of_an_existing_job_is_not_explained_away(mock_auth, mock_trigger, mock_live):
    """A job that does exist failed for some other reason — do not claim it is missing."""
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-euw4b-dev"])
    assert result.exit_code == 1
    assert "does not exist" not in result.output


@patch("climorc.sync.check_gcp_authentication")
def test_run_without_a_project_fails_clearly(mock_auth, monkeypatch):
    # Patch the settings object *this module* bound at import: a registry test may
    # have reloaded climorc.config, leaving config.settings a different instance.
    import climorc.sync

    monkeypatch.setattr(climorc.sync.settings.sync, "gcp_project", "")
    result = runner.invoke(app, ["bucket-sync", "run", "gcp-euw4b-dev"])
    assert result.exit_code == 1
    assert "no GCP project configured" in result.output


# --- list --check ---


@patch("climorc.sync._live_job_names", return_value=["transferJobs/myorg-gcp-euw4b-dev"])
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
