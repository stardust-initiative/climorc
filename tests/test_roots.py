"""Hand-applied Terraform roots rendered into the workspace (climorc.roots, climorc tf)."""

from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from climorc import roots
from climorc.app import app
from climorc.common.lifecycle import terraform_init_cmd
from climorc.utils.paths import tool_root

runner = CliRunner()


@pytest.fixture
def config_root(tmp_path, monkeypatch):
    root = tmp_path / "config"
    root.mkdir()
    monkeypatch.setenv("CLIMORC_HOME", str(root))
    return root


def test_every_shipped_root_is_known():
    known = roots.roots()
    assert {"bucket-sync", "gcp-workstations", "aws-account"} <= set(known)
    # Cost deployments are discovered from the tree, one per directory.
    for cloud in ("aws", "gcp"):
        for dep in (tool_root() / cloud / "cost-monitoring" / "deployments").iterdir():
            assert f"{cloud}-cost-{dep.name}" in known
    for root in known.values():
        assert root.tf_files(), f"{root.name} has no .tf files at {root.source}"


def test_unknown_root_names_the_known_ones():
    with pytest.raises(Exception, match="bucket-sync"):
        roots.get_root("nope")


@pytest.mark.parametrize("name", sorted(roots.roots()))
def test_render_links_climorc_tf_and_resolves_relative_sources(name, config_root):
    dep = roots.render_root(name)
    root = roots.get_root(name)

    for tf in root.tf_files():
        assert (dep / tf.name).resolve() == tf.resolve()
    # Every relative module source resolves from the rendered root as it does in the tree.
    for tf in root.tf_files():
        for rel in roots._SOURCE_RE.findall(tf.read_text()):
            assert (dep / rel).resolve() == (root.source / rel).resolve(), rel
            assert (dep / rel / "main.tf").is_file()
    # Nothing of the operator's, and no state, lands in climorc's own tree.
    assert dep.is_relative_to(roots.workspace_root())


def test_inputs_come_from_the_config_root(config_root):
    inputs = config_root / "terraform" / "bucket-sync"
    inputs.mkdir(parents=True)
    (inputs / "terraform.tfvars").write_text('project_id = "p"\n')
    (inputs / "backend.hcl").write_text('bucket = "b"\n')
    (inputs / "notes.md").write_text("not an input\n")

    dep = roots.render_root("bucket-sync")

    assert (dep / "terraform.tfvars").resolve() == (inputs / "terraform.tfvars").resolve()
    assert (dep / "backend.hcl").is_symlink()
    assert not (dep / "notes.md").exists()
    # backend.hcl is the per-root override terraform_init_cmd already honours.
    assert f"-backend-config={dep / 'backend.hcl'}" in terraform_init_cmd(dep)


def test_bucket_sync_gets_its_registry_path(config_root, monkeypatch, tmp_path):
    registry = tmp_path / "elsewhere" / "bucket-sync.yaml"
    registry.parent.mkdir()
    registry.write_text("jobs: {}\n")
    monkeypatch.setenv("CLIMORC_BUCKET_SYNC_FILE", str(registry))

    dep = roots.render_root("bucket-sync")

    assert f'bucket_sync_file = "{registry.resolve()}"' in (dep / "climorc.auto.tfvars").read_text()


def test_a_removed_input_is_unlinked_on_the_next_render(config_root):
    inputs = config_root / "terraform" / "gcp-workstations"
    inputs.mkdir(parents=True)
    (inputs / "extra.auto.tfvars").write_text('regions = ["x"]\n')
    dep = roots.render_root("gcp-workstations")
    assert (dep / "extra.auto.tfvars").is_symlink()

    (inputs / "extra.auto.tfvars").unlink()
    roots.render_root("gcp-workstations")

    assert not (dep / "extra.auto.tfvars").is_symlink()


def test_terraform_working_files_survive_a_render(config_root):
    dep = roots.render_root("bucket-sync")
    (dep / ".terraform").mkdir()
    (dep / ".terraform.lock.hcl").write_text("lock\n")

    roots.render_root("bucket-sync")

    assert (dep / ".terraform").is_dir()
    assert (dep / ".terraform.lock.hcl").read_text() == "lock\n"


# --- backward compatibility: older input locations -------------------------------


def test_vendored_layout_in_a_config_repo_still_works(config_root):
    """A config repo that copied the .tf files kept its tfvars beside them."""
    old = config_root / "bucket-sync"
    old.mkdir()
    (old / "terraform.tfvars").write_text('project_id = "old"\n')

    with patch("climorc.roots.console") as console:
        dep = roots.render_root("bucket-sync")

    assert (dep / "terraform.tfvars").resolve() == (old / "terraform.tfvars").resolve()
    warning = " ".join(str(c.args[0]) for c in console.print.call_args_list)
    assert "older location" in warning and str(config_root / "terraform" / "bucket-sync") in warning


def test_the_new_location_wins_over_an_older_copy(config_root):
    old = config_root / "bucket-sync"
    old.mkdir()
    (old / "terraform.tfvars").write_text('project_id = "old"\n')
    new = config_root / "terraform" / "bucket-sync"
    new.mkdir(parents=True)
    (new / "terraform.tfvars").write_text('project_id = "new"\n')

    dep = roots.render_root("bucket-sync")

    assert (dep / "terraform.tfvars").read_text() == 'project_id = "new"\n'


# --- roots without a remote backend keep state outside the cache --------------------


def test_local_state_lives_in_the_state_dir_not_the_workspace(config_root, monkeypatch, tmp_path):
    monkeypatch.setenv("CLIMORC_STATE_DIR", str(tmp_path / "state"))
    assert roots.get_root("aws-account").backend() is None

    dep = roots.render_root("aws-account")

    backend = (dep / "backend.tf").read_text()
    expected = tmp_path / "state" / "terraform" / "aws-account" / "terraform.tfstate"
    assert 'backend "local"' in backend and f'path = "{expected}"' in backend
    assert expected.parent.is_dir()
    # A local backend takes no bucket; passing one would make `terraform init` fail.
    assert not any(a.startswith("-backend-config") for a in terraform_init_cmd(dep))


def test_legacy_local_state_is_copied_once_and_never_overwritten(config_root, monkeypatch, tmp_path):
    monkeypatch.setenv("CLIMORC_STATE_DIR", str(tmp_path / "state"))
    old = config_root / "aws" / "terraform"
    old.mkdir(parents=True)
    (old / "terraform.tfstate").write_text('{"serial": 1}')
    target = tmp_path / "state" / "terraform" / "aws-account" / "terraform.tfstate"

    roots.render_root("aws-account")
    assert target.read_text() == '{"serial": 1}'
    assert (old / "terraform.tfstate").read_text() == '{"serial": 1}'  # copied, not moved

    target.write_text('{"serial": 2}')  # Terraform moved on
    with patch("climorc.roots.console") as console:
        roots.render_root("aws-account")
    assert target.read_text() == '{"serial": 2}'
    assert "reconcile" in " ".join(str(c.args[0]) for c in console.print.call_args_list)


def test_remote_backend_roots_write_no_local_backend(config_root):
    dep = roots.render_root("bucket-sync")
    assert (dep / "backend.tf").is_symlink()  # climorc's own, the gcs one
    assert any(a.startswith("-backend-config=bucket=") for a in terraform_init_cmd(dep))


# --- the CLI ---------------------------------------------------------------------


@patch("climorc.tf.run")
def test_tf_plan_renders_inits_and_passes_arguments_through(mock_run, config_root):
    result = runner.invoke(app, ["tf", "plan", "bucket-sync", "-target=foo", "-refresh=false"])

    assert result.exit_code == 0, result.output
    init, plan = (c.args[0] for c in mock_run.call_args_list)
    dep = roots.workspace_root() / "roots" / "bucket-sync"
    assert init[:3] == ["terraform", f"-chdir={dep}", "init"]
    assert plan == ["terraform", f"-chdir={dep}", "plan", "-target=foo", "-refresh=false"]


@patch("climorc.tf.run")
def test_tf_apply_leaves_the_confirmation_to_terraform(mock_run, config_root):
    runner.invoke(app, ["tf", "apply", "gcp-workstations"])
    apply_cmd = mock_run.call_args_list[-1].args[0]
    assert apply_cmd[2:] == ["apply"]  # no -auto-approve, no -input=false


@patch("climorc.tf.run")
def test_tf_rejects_an_unknown_root_before_running_anything(mock_run, config_root):
    result = runner.invoke(app, ["tf", "plan", "nope"])
    assert result.exit_code != 0
    mock_run.assert_not_called()


def test_tf_list_shows_every_root(config_root):
    result = runner.invoke(app, ["tf", "list"], env={"COLUMNS": "300"})
    assert result.exit_code == 0, result.output
    for name in roots.roots():
        assert name in result.output


def test_tf_render_prints_the_path_unwrapped(config_root):
    """The output feeds `terraform -chdir=$(...)`, so a narrow terminal must not wrap it."""
    result = runner.invoke(app, ["tf", "render", "aws-cost-account"], env={"COLUMNS": "20"})
    assert result.exit_code == 0, result.output
    assert result.output.strip().splitlines()[-1] == str(
        roots.workspace_root() / "roots" / roots.get_root("aws-cost-account").path
    )
