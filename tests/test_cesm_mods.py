"""clusters.yaml `cesm_mods`: parsing, merge, validation, and what reaches Ansible.

The mods defaults moved from `.env` (CLIMORC_CESM_MODS_*) into the registry so they
are declared cluster config. These pin: the per-cluster merge, the validation that
keeps a value from breaking the CESM_MODS_ALIASES list or the profile.d export, the
env `cluster configure` hands the cesm-common role (for THAT cluster only), and the
one-release fallback to the deprecated env settings.
"""

import pathlib

import pytest
import yaml
from typer.testing import CliRunner

import climorc.config as config
from climorc import registry
from climorc.app import app
from climorc.exceptions import ClimorcError
from climorc.utils.run import cesm_mods_env

runner = CliRunner()

ROOT = pathlib.Path(__file__).resolve().parents[1]

TOP = {
    "gh_org": "git@github.com:acme",
    "repo": "git@github.com:acme/acme-mods.git",
    "secret": "acme-deploy-key",
    "aliases": {
        "extra": {"url": "git@github.com:acme/extra.git", "secret": "extra-key"},
        "main": {"url": "git@github.com:acme/acme-mods.git"},
    },
}


@pytest.fixture
def legacy(mocker):
    """Set the deprecated CLIMORC_CESM_MODS_* settings."""

    def _set(**values):
        for key, value in values.items():
            mocker.patch.object(config.settings.cesm, key, value)

    return _set


def _registry(mocker, top=None, **per_cluster):
    """The fixture registry, with a top-level cesm_mods and per-cluster blocks."""
    reg = yaml.safe_load((ROOT / "tests" / "data" / "clusters-fixture.yaml").read_text())
    if top is not None:
        reg["cesm_mods"] = top
    for alias, block in per_cluster.items():
        alias = alias.replace("_", "-")
        for cloud in ("gcp", "aws"):
            if alias in reg[cloud]["clusters"]:
                reg[cloud]["clusters"][alias]["cesm_mods"] = block
    mocker.patch.object(config, "_CLUSTERS", reg)
    return reg


# --- resolve / merge ---------------------------------------------------------- #


def test_undeclared_is_none():
    assert registry.resolve_cesm_mods("c", None, None) is None


def test_top_level_applies_as_is():
    assert registry.resolve_cesm_mods("c", TOP, None) == TOP


def test_cluster_block_alone_counts_as_declared():
    assert registry.resolve_cesm_mods("c", None, {"ref": "dev"}) == {"ref": "dev"}


def test_explicit_empty_block_is_a_declaration():
    """`cesm_mods: {}` says "no mods repo" -- it must not fall back to .env."""
    assert registry.resolve_cesm_mods("c", {}, None) == {}


def test_scalars_replace_and_aliases_merge_by_name():
    mine = {
        "ref": "feature",
        "secret": "other-key",
        "aliases": {
            "extra": {"url": "git@github.com:acme/extra-fork.git"},
            "new": {"url": "git@github.com:acme/new.git", "secret": "new-key"},
        },
    }
    got = registry.resolve_cesm_mods("c", TOP, mine)
    assert got["gh_org"] == TOP["gh_org"]
    assert got["repo"] == TOP["repo"]
    assert got["secret"] == "other-key"
    assert got["ref"] == "feature"
    # The cluster's alias replaces the top-level one wholesale (its secret is not
    # inherited -- a fork is a different repo with a different key).
    assert got["aliases"] == {
        "extra": {"url": "git@github.com:acme/extra-fork.git"},
        "main": {"url": "git@github.com:acme/acme-mods.git"},
        "new": {"url": "git@github.com:acme/new.git", "secret": "new-key"},
    }
    # The input blocks are not mutated.
    assert TOP["aliases"]["extra"]["secret"] == "extra-key"


def test_null_values_are_unset():
    assert registry.resolve_cesm_mods("c", {"gh_org": None, "repo": "git@x:y/z.git"}, None) == {"repo": "git@x:y/z.git"}


def test_alias_serialization():
    assert registry.cesm_mods_aliases_str(TOP["aliases"]) == (
        "extra=git@github.com:acme/extra.git#extra-key main=git@github.com:acme/acme-mods.git"
    )
    assert registry.cesm_mods_aliases_str({}) == ""


# --- validation ----------------------------------------------------------------- #


@pytest.mark.parametrize(
    "block, needle",
    [
        ({"gh_ogr": "x"}, "did you mean 'gh_org'?"),
        ({"branch": "x"}, "'branch'"),
        ({"aliases": {"a": {"url": "git@x:y/a.git", "secrt": "k"}}}, "did you mean 'secret'?"),
        ({"aliases": {"a b": {"url": "git@x:y/a.git"}}}, "alias name 'a b'"),
        ({"aliases": {"a=b": {"url": "git@x:y/a.git"}}}, "alias name 'a=b'"),
        ({"aliases": {"a": {"secret": "k"}}}, "'url' is required"),
        ({"aliases": {"a": "git@x:y/a.git"}}, "must be a mapping"),
        ({"aliases": ["a"]}, "'aliases' must be a mapping"),
        ({"aliases": {"a": {"url": "git@x:y/a.git", "secret": "k#1"}}}, "may not contain '#'"),
        ({"aliases": {"a": {"url": "git@x:y/a.git#k"}}}, "may not contain '#'"),
        ({"secret": "has#hash"}, "may not contain '#'"),
        ({"repo": "git@x:y/a.git b"}, "whitespace"),
        ({"aliases": {"a": {"url": "git@x:y/a.git,b=c"}}}, "commas"),
        ({"ref": 'x"; rm -rf /'}, "quotes"),
        ({"gh_org": "$(id)"}, "'$'"),
        ({"ref": 7}, "non-empty string"),
        ({"ref": ""}, "non-empty string"),
        ("git@x:y/a.git", "must be a mapping"),
    ],
)
def test_invalid_blocks_are_rejected(block, needle):
    with pytest.raises(ClimorcError) as exc:
        registry.resolve_cesm_mods("c", block, None)
    assert needle in str(exc.value)


def test_errors_name_where_the_bad_value_is():
    with pytest.raises(ClimorcError) as exc:
        registry.resolve_cesm_mods("usc1-dev", TOP, {"ref": "a b"})
    assert "cluster 'usc1-dev'" in str(exc.value)
    with pytest.raises(ClimorcError) as exc:
        registry.resolve_cesm_mods("usc1-dev", {"ref": "a b"}, None)
    assert "top level" in str(exc.value)


# --- normalization --------------------------------------------------------------- #


def test_normalize_attaches_cesm_mods_on_both_clouds():
    gcp = registry.normalize_gcp(
        "x", {"zone": "europe-west4-b", "cesm_mods": {"ref": "dev"}}, prefix="p", project="q", cesm_mods=TOP
    )
    aws = registry.normalize_aws(
        "y", {"zone": "eu-north-1b", "compute": "hpc7a.96xlarge"}, prefix="p", profile="", cesm_mods=TOP
    )
    assert gcp["cesm_mods"]["ref"] == "dev" and gcp["cesm_mods"]["gh_org"] == TOP["gh_org"]
    assert aws["cesm_mods"] == TOP


def test_normalize_omits_cesm_mods_when_undeclared():
    cfg = registry.normalize_gcp("x", {"zone": "europe-west4-b"}, prefix="p", project="q")
    assert "cesm_mods" not in cfg


def test_explicit_schema_entries_get_it_too():
    """An entry naming its own deployment_dir is passed through, but its cesm_mods is
    still resolved -- the raw per-cluster block must not reach Ansible unmerged."""
    entry = {"deployment_dir": "d", "ansible_inventory": "i", "cesm_mods": {"ref": "dev"}}
    cfg = registry.normalize_gcp("x", entry, prefix="p", project="q", cesm_mods=TOP)
    assert cfg["cesm_mods"]["ref"] == "dev" and cfg["cesm_mods"]["repo"] == TOP["repo"]
    cfg = registry.normalize_aws("x", {"deployment_dir": "d"}, prefix="p", profile="")
    assert "cesm_mods" not in cfg


def test_per_cluster_block_is_validated():
    with pytest.raises(ClimorcError):
        registry.normalize_aws("x", {"zone": "eu-north-1b", "cesm_mods": {"bogus": 1}}, prefix="p", profile="")


def test_registry_override_reaches_only_its_cluster(mocker):
    _registry(mocker, TOP, beta_dev={"ref": "feature"})
    gcp = config.settings.gcp.cluster_configs
    aws = config.settings.aws.cluster_configs
    assert gcp["beta-dev"]["cesm_mods"]["ref"] == "feature"
    for alias, cfg in {**gcp, **aws}.items():
        if alias != "beta-dev":
            assert cfg["cesm_mods"] == TOP, alias


# --- the env `cluster configure` hands Ansible ----------------------------------- #


def test_env_from_registry():
    env = cesm_mods_env({"alias": "c", "cesm_mods": {**TOP, "ref": "v1.2"}})
    assert env == {
        "CLIMORC_CESM_MODS_GH_ORG": "git@github.com:acme",
        "CLIMORC_CESM_MODS_REPO": "git@github.com:acme/acme-mods.git",
        "CLIMORC_CESM_MODS_SECRET": "acme-deploy-key",
        "CLIMORC_CESM_MODS_REF": "v1.2",
        "CLIMORC_CESM_MODS_ALIASES": (
            "extra=git@github.com:acme/extra.git#extra-key main=git@github.com:acme/acme-mods.git"
        ),
    }


def test_env_sets_every_var_so_nothing_leaks_from_the_shell():
    """Unset keys are exported EMPTY (the role treats '' as unset), so an operator's
    stray CLIMORC_CESM_MODS_* cannot ride os.environ onto the cluster."""
    env = cesm_mods_env({"alias": "c", "cesm_mods": {"ref": "x"}})
    assert set(env) == {
        "CLIMORC_CESM_MODS_GH_ORG",
        "CLIMORC_CESM_MODS_REPO",
        "CLIMORC_CESM_MODS_SECRET",
        "CLIMORC_CESM_MODS_REF",
        "CLIMORC_CESM_MODS_ALIASES",
    }
    assert env["CLIMORC_CESM_MODS_REF"] == "x"
    assert {v for k, v in env.items() if k != "CLIMORC_CESM_MODS_REF"} == {""}


def test_no_config_anywhere_is_silent(capsys):
    env = cesm_mods_env({"alias": "c"})
    assert set(env.values()) == {""}
    assert capsys.readouterr().out == ""


def test_fallback_to_deprecated_env_warns(legacy, capsys):
    legacy(mods_gh_org="git@github.com:acme", mods_aliases="x=git@github.com:acme/x.git#k")
    env = cesm_mods_env({"alias": "c"})
    assert env["CLIMORC_CESM_MODS_GH_ORG"] == "git@github.com:acme"
    assert env["CLIMORC_CESM_MODS_ALIASES"] == "x=git@github.com:acme/x.git#k"
    assert env["CLIMORC_CESM_MODS_REF"] == ""
    out = capsys.readouterr().out
    assert "Deprecated" in out and "clusters.yaml" in out
    assert len(out.strip().splitlines()) == 1


def test_registry_wins_and_a_differing_env_is_reported(legacy, capsys):
    legacy(mods_gh_org="git@github.com:other")
    env = cesm_mods_env({"alias": "c", "cesm_mods": TOP})
    assert env["CLIMORC_CESM_MODS_GH_ORG"] == TOP["gh_org"]
    out = capsys.readouterr().out
    assert "CLIMORC_CESM_MODS_GH_ORG" in out and "ignored" in out


def test_registry_and_matching_env_is_silent(legacy, capsys):
    """Mid-migration (both set, same values) should not nag. Alias order and
    separators do not count as a difference."""
    legacy(
        mods_gh_org=TOP["gh_org"],
        mods_aliases="main=git@github.com:acme/acme-mods.git, extra=git@github.com:acme/extra.git#extra-key",
    )
    cesm_mods_env({"alias": "c", "cesm_mods": TOP})
    assert capsys.readouterr().out == ""


# --- configure, end to end (run mocked) ------------------------------------------ #


@pytest.mark.parametrize(
    "cloud, alias, other, auth",
    [
        ("gcp", "beta-dev", "alpha", "climorc.gcp.cluster.check_gcp_authentication"),
        ("aws", "delta-dev", "delta", "climorc.aws.cluster.check_aws_authentication"),
    ],
)
def test_configure_passes_the_clusters_own_mods(mocker, cloud, alias, other, auth):
    _registry(mocker, TOP, **{alias.replace("-", "_"): {"ref": "feature"}})
    mocker.patch(auth)
    run = mocker.patch(f"climorc.{cloud}.cluster.run")

    for name in (alias, other):
        result = runner.invoke(app, [cloud, "cluster", "configure", name])
        assert result.exit_code == 0, result.output

    mine, theirs = (c.kwargs["env"] for c in run.call_args_list)
    assert mine["CLIMORC_CESM_MODS_REF"] == "feature"
    assert theirs["CLIMORC_CESM_MODS_REF"] == ""
    for env in (mine, theirs):
        assert env["CLIMORC_CESM_MODS_GH_ORG"] == TOP["gh_org"]
        assert env["CLIMORC_CESM_MODS_SECRET"] == TOP["secret"]
        assert "extra=git@github.com:acme/extra.git#extra-key" in env["CLIMORC_CESM_MODS_ALIASES"]
        # Still the full admin env (org identity etc.).
        assert "CLIMORC_PREFIX" in env


def test_configure_falls_back_to_env_with_a_warning(mocker, legacy):
    """The suite's registry (the fixture) declares no cesm_mods: .env still works."""
    legacy(mods_repo="git@github.com:acme/m.git")
    mocker.patch("climorc.gcp.cluster.check_gcp_authentication")
    run = mocker.patch("climorc.gcp.cluster.run")
    result = runner.invoke(app, ["gcp", "cluster", "configure", "alpha"])
    assert result.exit_code == 0, result.output
    assert run.call_args.kwargs["env"]["CLIMORC_CESM_MODS_REPO"] == "git@github.com:acme/m.git"
    assert "Deprecated" in result.output


# --- clusters show --------------------------------------------------------------- #


def test_clusters_show_displays_the_resolved_block(mocker):
    _registry(mocker, TOP, beta_dev={"ref": "feature"})
    result = runner.invoke(app, ["clusters", "show", "beta-dev"])
    assert result.exit_code == 0, result.output
    shown = yaml.safe_load(result.output)["cesm_mods"]
    assert shown["ref"] == "feature" and shown["gh_org"] == TOP["gh_org"]
    assert shown["aliases"]["extra"]["secret"] == "extra-key"


# --- the shipped files ------------------------------------------------------------ #


def _example_block() -> dict:
    """The commented `cesm_mods:` block in clusters.yaml.example, uncommented."""
    lines = (ROOT / "clusters.yaml.example").read_text().splitlines()
    start = lines.index("# cesm_mods:")
    block = []
    for line in lines[start:]:
        if line.strip() == "#":
            break
        block.append(line[2:])
    return yaml.safe_load("\n".join(block))["cesm_mods"]


def test_example_block_is_valid_and_complete(mocker):
    """The example ships commented (no placeholder default on a fresh checkout), so
    the suite's registry never parses it -- parse it here, so it cannot rot onto a
    stale schema the way the cluster entries once did."""
    block = _example_block()
    assert set(block) == registry.CESM_MODS_KEYS
    resolved = registry.resolve_cesm_mods("c", block, None)
    assert resolved["aliases"]["extra"]["secret"] == "extra-mods-deploy-key"
    assert "secret" not in resolved["aliases"]["main"]
    # And it works as a real registry block, merged under the documented override.
    _registry(mocker, block, beta_dev={"ref": "my-feature-branch"})
    cfgs = config.settings.gcp.cluster_configs
    assert cfgs["beta-dev"]["cesm_mods"]["ref"] == "my-feature-branch"
    assert cfgs["alpha"]["cesm_mods"]["ref"] == "main"


def test_a_local_registrys_mods_are_valid():
    """A clusters.yaml beside the checkout (a local, untracked one) must
    resolve for every cluster -- the suite otherwise only ever reads the example."""
    path = ROOT / "clusters.yaml"
    if not path.is_file():
        pytest.skip("no clusters.yaml beside the checkout (installed or config-split layout)")
    reg = yaml.safe_load(path.read_text()) or {}
    for cloud in ("gcp", "aws"):
        for alias, entry in ((reg.get(cloud) or {}).get("clusters") or {}).items():
            registry.resolve_cesm_mods(alias, reg.get("cesm_mods"), (entry or {}).get("cesm_mods"))
