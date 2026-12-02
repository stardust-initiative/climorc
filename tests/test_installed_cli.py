"""End-to-end tests against the *installed console script*, in a subprocess.

Every other test imports ``climorc.app`` in-process from the source tree, with
``pythonpath = ["."]`` supplying the repo root. That is a structural blind spot:
it cannot see anything that depends on how climorc was invoked — entry-point
resolution, config discovery relative to the current directory, or the error
boundary that turns a ``ClimorcError`` into a sentence instead of a traceback.

Those are exactly the things that broke when config moved out into its own
repository, so they get a real subprocess and a real working directory here.
"""

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

#: The console script installed next to the interpreter running the tests.
_CLI = Path(sys.executable).parent / ("climorc.exe" if os.name == "nt" else "climorc")


@pytest.fixture(scope="session")
def cli() -> Path:
    if _CLI.is_file():
        return _CLI
    found = shutil.which("climorc")
    if found:
        return Path(found)
    pytest.skip("climorc console script not installed in this environment (run `uv sync`)")


def run(cli: Path, *args: str, cwd: Path, home: Path | None = None) -> subprocess.CompletedProcess:
    """Invoke the console script with a clean environment.

    ``CLIMORC_*`` is stripped from the inherited environment so a developer's own
    ``.env``/registry cannot leak in and make a failing case look like it passes.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLIMORC_")}
    if home is not None:
        env["CLIMORC_HOME"] = str(home)
    return subprocess.run([str(cli), *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def test_version_runs_without_any_config(cli, tmp_path):
    result = run(cli, "--version", cwd=tmp_path, home=tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("climorc ")
    assert "unknown" not in result.stdout


def test_help_runs_without_any_config(cli, tmp_path):
    """The regression this suite exists for: with no registry reachable, importing
    the app used to resolve a cluster alias at import time and kill every command,
    ``--help`` included."""
    result = run(cli, "--help", cwd=tmp_path, home=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr
    for expected in ("doctor", "aws", "gcp", "bucket-sync"):
        assert expected in result.stdout


def test_missing_registry_gives_guidance_not_a_traceback(cli, tmp_path):
    result = run(cli, "bucket-sync", "run", "some-job", cwd=tmp_path, home=tmp_path)
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "Traceback" not in combined
    assert "No sync jobs are configured" in combined
    assert "bucket-sync.yaml" in combined


def test_config_is_discovered_from_the_working_directory(cli, tmp_path):
    """A config directory that is not the climorc checkout is actually used.

    Discovery walks up from the current directory, so this also covers being
    invoked from a subdirectory of the config repo.
    """
    config_repo = tmp_path / "my-config-repo"
    nested = config_repo / "runs" / "2026"
    nested.mkdir(parents=True)
    (config_repo / ".env").write_text("CLIMORC_PREFIX=acme\n")
    (config_repo / "bucket-sync.yaml").write_text(
        textwrap.dedent("""\
            dest_bucket: "{prefix}-sink"
            project: acme-project
            interval_hours: 6
            jobs:
              only-job-in-this-config:
                cloud: aws
                source_bucket: "{prefix}-source"
                dest_prefix: output/only/
                minute: 0
            """)
    )

    result = run(cli, "bucket-sync", "list", cwd=nested)  # no CLIMORC_HOME: pure cwd walk-up

    assert result.returncode == 0, result.stdout + result.stderr
    assert "only-job-in-this-config" in result.stdout
    # `{prefix}` resolved from the config repo's own .env, not from climorc's.
    assert "acme-sink" in result.stdout


def test_climorc_home_overrides_the_working_directory(cli, tmp_path):
    """An explicit CLIMORC_HOME wins over a config that happens to be in cwd."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "bucket-sync.yaml").write_text(
        "dest_bucket: from-home\nproject: p\ninterval_hours: 1\njobs:\n  job-from-home: {cloud: aws,"
        " source_bucket: b, dest_prefix: d/, minute: 0}\n"
    )
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "bucket-sync.yaml").write_text(
        "dest_bucket: from-cwd\nproject: p\ninterval_hours: 1\njobs:\n  job-from-cwd: {cloud: aws,"
        " source_bucket: b, dest_prefix: d/, minute: 0}\n"
    )

    result = run(cli, "bucket-sync", "list", cwd=decoy, home=home)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "job-from-home" in result.stdout
    assert "job-from-cwd" not in result.stdout
