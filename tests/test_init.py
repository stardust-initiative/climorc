"""`climorc init` and the per-user config root it creates."""

import stat
import tomllib

import yaml
from typer.testing import CliRunner

from climorc.app import app
from climorc.utils import paths

runner = CliRunner()


def _init(*args):
    result = runner.invoke(app, ["init", *args], input="")
    assert result.exit_code == 0, result.output
    return result


def test_init_defaults_to_the_user_config_dir(tmp_path, monkeypatch):
    home = tmp_path / "cfg"
    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(home))
    _init("--prefix", "acme", "--gcp-project", "acme-cloud")

    assert (home / ".env").read_text().startswith("# ====")  # the documented template
    reg = yaml.safe_load((home / "clusters.yaml").read_text())
    assert reg == {"prefix": "acme", "gcp": {"project": "acme-cloud"}}
    assert stat.S_IMODE((home / ".env.local").stat().st_mode) == 0o600
    assert not (home / "pyproject.toml").exists()


def test_init_root_is_found_from_any_directory(tmp_path, monkeypatch):
    """The point of the home dir: no repo, no cwd, still configured."""
    home = tmp_path / "cfg"
    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(home))
    _init("--prefix", "acme")
    elsewhere = tmp_path / "somewhere" / "else"
    elsewhere.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)
    assert paths.project_root() == home.resolve()
    assert paths.writable_root() == home.resolve()


def test_init_repo_pins_this_climorc(tmp_path):
    target = tmp_path / "acme-climorc"
    _init(str(target), "--repo", "--prefix", "acme", "--gcp-project", "")

    pyproject = tomllib.loads((target / "pyproject.toml").read_text())
    from climorc import __version__

    assert pyproject["project"]["name"] == "acme-climorc"
    assert pyproject["project"]["dependencies"] == ["climorc"]
    assert pyproject["tool"]["uv"]["package"] is False
    assert pyproject["tool"]["uv"]["sources"]["climorc"]["tag"] == f"v{__version__}"
    ignored = (target / ".gitignore").read_text().splitlines()
    assert ".env.local" in ignored and ".env" not in ignored
    assert "gcp" not in (yaml.safe_load((target / "clusters.yaml").read_text()) or {})


def test_init_never_clobbers_without_force(tmp_path):
    target = tmp_path / "cfg"
    target.mkdir()
    (target / "clusters.yaml").write_text("prefix: mine\n")
    result = _init(str(target), "--prefix", "other", "--gcp-project", "")
    assert "kept" in result.output
    assert (target / "clusters.yaml").read_text() == "prefix: mine\n"

    _init(str(target), "--prefix", "other", "--gcp-project", "", "--force")
    assert yaml.safe_load((target / "clusters.yaml").read_text())["prefix"] == "other"


def test_env_example_ships_in_the_wheel():
    """init copies it from the tool tree; an installed climorc must carry it."""
    cfg = tomllib.loads((paths.tool_root() / "pyproject.toml").read_text())
    assert ".env.example" in cfg["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]


# --- the config root, as reads and writes see it ------------------------------------


def test_project_root_prefers_a_repo_you_are_standing_in(tmp_path, monkeypatch):
    home = tmp_path / "cfg"
    home.mkdir()
    (home / ".env").write_text("")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "clusters.yaml").write_text("")
    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(home))
    monkeypatch.chdir(repo)
    assert paths.project_root() == repo.resolve()


def test_an_empty_user_dir_is_not_a_config_root(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.chdir(tmp_path)
    assert paths.located_root() is None
    assert paths.project_root() == paths.tool_root()


def test_writes_never_land_in_the_tool_tree(tmp_path, monkeypatch):
    """With no config anywhere, `clusters add --write` used to target climorc's own tree
    -- site-packages, for an installed climorc. It goes to the user config dir now."""
    from climorc.clusters import registry_path

    home = tmp_path / "cfg"
    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(home))
    monkeypatch.chdir(tmp_path)
    assert registry_path() == home.resolve() / "clusters.yaml"


def test_add_to_registry_creates_the_directory(tmp_path):
    from climorc import discovery

    target = tmp_path / "new" / "clusters.yaml"
    discovery.add_to_registry(target, "gcp", "euw4", {"zone": "europe-west4-b"})
    assert yaml.safe_load(target.read_text())["gcp"]["clusters"]["euw4"] == {"zone": "europe-west4-b"}


def test_doctor_sees_config_in_the_user_dir(tmp_path, monkeypatch):
    from climorc import doctor

    home = tmp_path / "cfg"
    home.mkdir()
    (home / ".env").write_text("")
    (home / "clusters.yaml").write_text("")
    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(home))
    monkeypatch.chdir(tmp_path)
    by_name = {r.name: r for r in doctor._check_config()}
    assert by_name[".env"].status == "ok"
    assert by_name["clusters.yaml"].status == "ok"
    assert by_name["bucket-sync.yaml"].status == "warn"


def test_doctor_warns_on_the_placeholder_prefix_even_without_an_env(tmp_path, monkeypatch):
    """The prefix can come from clusters.yaml, so its check must not hang off .env."""
    from climorc import config, doctor

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config.settings.aws, "prefix", "myorg")
    by_name = {r.name: r for r in doctor._check_config()}
    assert by_name[".env"].status == "warn"
    assert by_name["CLIMORC_PREFIX"].status == "warn"
