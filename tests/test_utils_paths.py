"""Tests for climorc.utils.paths — the tool root vs. the user's config root."""

import pytest

from climorc.utils.paths import CONFIG_MARKERS, project_root, tool_root


def test_tool_root_is_the_climorc_tree():
    root = tool_root()
    assert root.is_absolute()
    assert (root / "pyproject.toml").is_file()
    assert (root / "climorc").is_dir()


def test_tool_root_is_stable():
    assert tool_root() == tool_root()


def test_project_root_honours_climorc_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    assert project_root() == tmp_path.resolve()


def test_climorc_home_wins_over_a_marker_in_cwd(tmp_path, monkeypatch):
    """An explicit CLIMORC_HOME is not overridden by an incidental marker nearby."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "clusters.yaml").write_text("aws: {}\n")
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    monkeypatch.chdir(elsewhere)
    assert project_root() == tmp_path.resolve()


@pytest.mark.parametrize("marker", CONFIG_MARKERS)
def test_project_root_walks_up_from_cwd_to_a_marker(tmp_path, monkeypatch, marker):
    """The point of the module: config is found relative to where you invoked
    climorc, not relative to where climorc happens to be installed."""
    config_dir = tmp_path / "my-config-repo"
    nested = config_dir / "a" / "b"
    nested.mkdir(parents=True)
    (config_dir / marker).write_text("")
    monkeypatch.delenv("CLIMORC_HOME", raising=False)
    monkeypatch.chdir(nested)
    assert project_root() == config_dir.resolve()


def test_project_root_falls_back_to_the_tool_tree(tmp_path, monkeypatch):
    """Single-checkout case: no config above cwd, so the climorc tree (which is
    also the config tree when you clone and run from it) is used."""
    monkeypatch.delenv("CLIMORC_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    assert project_root() == tool_root()
