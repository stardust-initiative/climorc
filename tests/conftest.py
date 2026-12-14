"""Shared test fixtures for climorc tests."""

import os
import pathlib
import subprocess
from pathlib import Path

import pytest
import yaml
from pydantic_settings import BaseSettings
from typer.testing import CliRunner

# The suite's registry is the fictional fixture the render snapshot uses, not the
# shipped example: tests must not depend on what an example file happens to contain.
# Set before climorc is imported, because the registry is read at import and CLI
# option defaults (`--cluster`, `--zone`, ...) are bound from it then.
_FIXTURE_REGISTRY = pathlib.Path(__file__).resolve().parent / "data" / "clusters-fixture.yaml"
os.environ["CLIMORC_CLUSTERS_FILE"] = str(_FIXTURE_REGISTRY)

import climorc.config as config  # noqa: E402
from climorc.app import app  # noqa: E402

# The singleton the CLI modules bound at import (`from climorc.config import
# settings`). Captured here before any test calls importlib.reload(config),
# which would rebind config.settings to a new object the modules don't use.
_SETTINGS = config.settings


@pytest.fixture(autouse=True)
def no_collection_installs(monkeypatch):
    """`cluster configure` installs missing Ansible collections from Galaxy first.

    Tests that drive configure must not reach the network for that; test_galaxy.py
    exercises the real function.
    """
    monkeypatch.setattr("climorc.gcp.cluster.ensure_collections", lambda: None)
    monkeypatch.setattr("climorc.aws.cluster.ensure_collections", lambda: None)
    # Likewise registering the operator's SSH key with OS Login (test_oslogin.py).
    monkeypatch.setattr("climorc.gcp.cluster.ensure_os_login_key", lambda project: Path("/keys/google_compute_engine"))


@pytest.fixture(autouse=True)
def no_sleep_inhibitor(monkeypatch):
    """run() would wrap commands in systemd-inhibit/caffeinate on a developer's machine
    but not in CI; keep the commands tests see identical everywhere."""
    monkeypatch.setattr("climorc.utils.run._inhibitor", lambda why: [])


@pytest.fixture(autouse=True)
def hermetic_settings(monkeypatch, tmp_path_factory):
    """Isolate every test from the developer's real ``.env`` / ``CLIMORC_*`` env.

    The ``climorc.config.settings`` singleton is built from ``.env`` at import, so
    a developer whose ``.env`` sets e.g. ``CLIMORC_PREFIX=acme`` would flip the
    prefix-composed defaults (``myorg-*``) that CLI-invoking tests assert on. Clear
    the env and rebuild the singleton's sub-settings with ``_env_file=None`` so
    tests always see the built-in defaults, matching CI (which has no ``.env``).
    """
    for key in [k for k in os.environ if k.startswith("CLIMORC_")]:
        monkeypatch.delenv(key, raising=False)

    # Clearing CLIMORC_WORKSPACE alone would send every render to the operator's REAL
    # workspace (~/.cache/climorc/workspace), overwriting live deployments' tfvars with
    # these test defaults (project_id = "", myorg-* buckets). A deploy running beside
    # the suite then reads them mid-flight: `deploy.sh` failed with "PROJECT_ID is
    # required" exactly that way. Every test renders into its own throwaway dir.
    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path_factory.mktemp("workspace")))
    # Same for the per-user config root: an operator's real ~/.config/climorc is part of
    # the search path, and would answer for every test that expects none.
    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(tmp_path_factory.mktemp("user-config")))

    # Pin the registry to the fixture, so the suite does not depend on whether a real
    # `clusters.yaml` happens to exist beside it. Discovery is
    # CLIMORC_CLUSTERS_FILE -> clusters.yaml -> clusters.yaml.example, and it runs at
    # MODULE IMPORT (`_CLUSTERS = _load_clusters()`), so setting the env var here would
    # be too late -- the module-level dict is patched instead. Without this, adding a
    # real clusters.yaml to the repo flips dozens of assertions in files that never
    # mention the registry. Tests wanting a different registry set the env var and
    # reload config themselves.
    _root = pathlib.Path(__file__).resolve().parents[1]
    monkeypatch.setattr(config, "_CLUSTERS", yaml.safe_load(_FIXTURE_REGISTRY.read_text()) or {})

    # Same reasoning, same mechanism, for the bucket-sync registry: it resolves
    # CLIMORC_BUCKET_SYNC_FILE -> bucket-sync.yaml -> bucket-sync.yaml.example at import,
    # and a real bucket-sync.yaml beside it carries the operator's own `project:` and job
    # aliases -- which is exactly what test_sync_defaults and test_sync_jobs_property
    # assert the *example* values of.
    _bsync_example = _root / "bucket-sync.yaml.example"
    monkeypatch.setattr(config, "_BUCKET_SYNC", yaml.safe_load(_bsync_example.read_text()) or {})

    # Patch BOTH the captured singleton and whatever ``config.settings`` currently
    # points at. The registry tests call importlib.reload(config), which rebinds
    # config.settings to a NEW object built from the real .env; code that resolves
    # the singleton live (climorc_env, terraform_init_cmd — deliberately, so it
    # survives those reloads) would otherwise read the developer's real values and
    # fail only when the suite runs in full.
    targets = [_SETTINGS]
    if config.settings is not _SETTINGS:
        targets.append(config.settings)

    # Derived from the Settings model rather than a hand-written list: a new
    # sub-settings section would otherwise silently keep reading the real .env,
    # and the resulting failure (the dev's real bucket != the "myorg-*" default)
    # looks like a bug in the code under test rather than a gap here.
    for target in targets:
        for name, field in type(target).model_fields.items():
            cls = field.annotation
            if isinstance(cls, type) and issubclass(cls, BaseSettings):
                # `default_cluster`'s default is bound when config is (re)imported. A test
                # that reloads config to "restore" it re-reads whatever registry discovery
                # finds then (the shipped example), so pass the pinned registry's value;
                # the region/zone/bucket defaults are derived from it at construction.
                kwargs = {}
                if "default_cluster" in cls.model_fields:
                    kwargs["default_cluster"] = config._cloud_default_cluster(name)
                monkeypatch.setattr(target, name, cls(_env_file=None, **kwargs))


@pytest.fixture
def runner():
    """Typer CliRunner for invoking CLI commands."""
    return CliRunner()


@pytest.fixture
def cli_app():
    """The root Typer app."""
    return app


def make_subprocess_result(stdout="", stderr="", returncode=0):
    """Factory for subprocess.CompletedProcess objects."""
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


@pytest.fixture
def mock_aws_auth(mocker):
    """Mock AWS authentication to always pass."""
    return mocker.patch("climorc.aws.auth.check_aws_authentication")


@pytest.fixture
def mock_gcp_auth(mocker):
    """Mock GCP authentication to always pass."""
    return mocker.patch("climorc.gcp.auth.check_gcp_authentication")


@pytest.fixture
def mock_gcp_project(mocker):
    """Mock get_gcp_project_id to return a test project."""
    return mocker.patch("climorc.gcp.auth.get_gcp_project_id", return_value="test-project")
