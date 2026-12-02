"""Tests for climorc.aws.cesm CLI commands."""

from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()


# --- suggest-tasks ---


def test_suggest_tasks_b_compset():
    result = runner.invoke(app, ["aws", "cesm", "suggest-tasks", "B1850", "f19_g17"])
    assert result.exit_code == 0
    assert "B1850" in result.output
    assert "ATM" in result.output
    assert "OCN" in result.output


def test_suggest_tasks_f_compset():
    result = runner.invoke(app, ["aws", "cesm", "suggest-tasks", "FHIST", "f09_g17"])
    assert result.exit_code == 0
    assert "FHIST" in result.output
    assert "NTASKS=" in result.output


def test_suggest_tasks_with_nodes():
    result = runner.invoke(app, ["aws", "cesm", "suggest-tasks", "B1850", "f19_g17", "--nodes", "4"])
    assert result.exit_code == 0
    assert "4 node" in result.output


def test_suggest_tasks_no_xmlchange():
    result = runner.invoke(
        app,
        ["aws", "cesm", "suggest-tasks", "B1850", "f19_g17", "--no-xmlchange"],
    )
    assert result.exit_code == 0
    assert "xmlchange commands" not in result.output


def test_suggest_tasks_missing_args():
    result = runner.invoke(app, ["aws", "cesm", "suggest-tasks"])
    assert result.exit_code != 0
