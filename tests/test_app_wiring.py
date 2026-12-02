"""Tests for CLI app wiring — every command's --help must work."""

import pytest
from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()

# All CLI command paths that should produce --help output.
# Organized by sub-app hierarchy.
HELP_PATHS = [
    # Root
    [],
    # AWS top-level
    ["aws"],
    # AWS login
    ["aws", "login"],
    # AWS CESM
    ["aws", "cesm"],
    ["aws", "cesm", "ssh"],
    ["aws", "cesm", "status"],
    ["aws", "cesm", "suggest-tasks"],
    ["aws", "cesm", "download"],
    ["aws", "cesm", "upload"],
    # AWS image (top-level: build + list)
    ["aws", "image"],
    ["aws", "image", "build"],
    ["aws", "image", "list"],
    # AWS cluster lifecycle
    ["aws", "cluster"],
    ["aws", "cluster", "configure"],
    ["aws", "cluster", "deploy"],
    ["aws", "cluster", "destroy"],
    # AWS deploy-key
    ["aws", "deploy-key"],
    ["aws", "deploy-key", "create"],
    # AWS Workstation
    ["aws", "ws"],
    ["aws", "ws", "launch"],
    ["aws", "ws", "list"],
    ["aws", "ws", "start"],
    ["aws", "ws", "stop"],
    ["aws", "ws", "destroy"],
    ["aws", "ws", "ssh"],
    ["aws", "ws", "code"],
    ["aws", "ws", "download"],
    ["aws", "ws", "upload"],
    ["aws", "ws", "setup-claude"],
    # GCP top-level
    ["gcp"],
    # GCP login
    ["gcp", "login"],
    # GCP CESM
    ["gcp", "cesm"],
    ["gcp", "cesm", "ssh"],
    ["gcp", "cesm", "status"],
    ["gcp", "cesm", "suggest-tasks"],
    ["gcp", "cesm", "download"],
    ["gcp", "cesm", "upload"],
    # GCP image (top-level: build + list)
    ["gcp", "image"],
    ["gcp", "image", "build"],
    ["gcp", "image", "list"],
    # GCP cluster lifecycle
    ["gcp", "cluster"],
    ["gcp", "cluster", "configure"],
    ["gcp", "cluster", "create"],
    ["gcp", "cluster", "deploy"],
    ["gcp", "cluster", "destroy"],
    # GCP deploy-key
    ["gcp", "deploy-key"],
    ["gcp", "deploy-key", "create"],
    # GCP Workstation
    ["gcp", "ws"],
    ["gcp", "ws", "launch"],
    ["gcp", "ws", "list"],
    ["gcp", "ws", "ssh"],
    ["gcp", "ws", "start"],
    ["gcp", "ws", "stop"],
    ["gcp", "ws", "destroy"],
    ["gcp", "ws", "code"],
    ["gcp", "ws", "download"],
    ["gcp", "ws", "upload"],
    # Bucket sync
    ["bucket-sync"],
    ["bucket-sync", "list"],
    ["bucket-sync", "run"],
    # Observe (ClickHouse Cloud start/stop)
    ["observe"],
    ["observe", "start"],
    ["observe", "stop"],
    ["observe", "status"],
    # Top-level doctor (env preflight)
    ["doctor"],
]


@pytest.mark.parametrize(
    "path",
    HELP_PATHS,
    ids=[" ".join(p) if p else "root" for p in HELP_PATHS],
)
def test_help_output(path):
    result = runner.invoke(app, path + ["--help"])
    assert result.exit_code == 0, f"--help failed for '{' '.join(path)}': {result.output}"
    assert "Usage" in result.output or "usage" in result.output.lower()
