"""Hand-applied Terraform roots rendered into the workspace (climorc.roots, climorc tf)."""

import re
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
    assert {"bucket-sync", "gcp-workstations"} <= set(known)
    # The AWS account bootstrap is a documented one-off, not something to apply in one command.
    assert not any(r.path == "aws/terraform" for r in known.values())
    # Cost deployments are discovered from the tree, one per directory -- except the
    # per-cluster template, which is never a root of its own.
    for cloud in ("aws", "gcp"):
        for dep in (tool_root() / cloud / "cost-monitoring" / "deployments").iterdir():
            if dep.name == roots.CLUSTER_TEMPLATE:
                assert f"{cloud}-cost-{dep.name}" not in known
            else:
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


# --- every root keeps its state remotely ----------------------------------------


def test_a_root_without_a_remote_backend_is_refused(config_root, monkeypatch):
    """Its state would land in the workspace, which is a cache."""
    monkeypatch.setattr(roots.Root, "backend", lambda self: None)
    with pytest.raises(Exception, match="no remote backend"):
        roots.render_root("bucket-sync")


def test_roots_use_climorcs_backend_and_the_derived_bucket(config_root):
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
    result = runner.invoke(app, ["tf", "render", "gcp-workstations"], env={"COLUMNS": "20"})
    assert result.exit_code == 0, result.output
    assert result.output.strip().splitlines()[-1] == str(
        roots.workspace_root() / "roots" / roots.get_root("gcp-workstations").path
    )


# --- per-cluster cost roots ---------------------------------------------------------


def _cluster_roots(cloud):
    return {n: r for n, r in roots.roots().items() if r.instance and n.startswith(f"{cloud}-cost-")}


@pytest.mark.parametrize("cloud", ["aws", "gcp"])
def test_one_cost_root_per_cluster_in_the_registry(cloud):
    """Not per-cluster directories in climorc's tree, named after one org's clusters."""
    import climorc.config

    aliases = set(getattr(climorc.config.settings, cloud).cluster_configs)
    assert aliases, "the example registry should define clusters for both clouds"
    assert {r.instance for r in _cluster_roots(cloud).values()} == aliases


def test_cluster_cost_root_renders_with_its_own_dir_state_and_identity(config_root):
    import climorc.config

    alias, cfg = next(iter(climorc.config.settings.gcp.cluster_configs.items()))
    dep = roots.render_root(f"gcp-cost-{alias}")
    # Its own directory, at the template's depth, so ../../modules resolves.
    assert dep == roots.workspace_root() / "roots" / "gcp" / "cost-monitoring" / "deployments" / alias
    assert (dep / "../../modules/budget/main.tf").resolve().is_file()
    # Its own state prefix, picked up by init.
    assert f'prefix = "gcp/cost-monitoring/{alias}"' in (dep / "climorc.backend.hcl").read_text()
    assert f"-backend-config={dep / 'climorc.backend.hcl'}" in terraform_init_cmd(dep)
    # The cluster's identity comes from clusters.yaml, not from tfvars.
    auto = (dep / "climorc.auto.tfvars").read_text()
    assert f'cluster = "{cfg["cluster_name"]}"' in re.sub(r" +", " ", auto)


def test_two_clusters_never_share_a_render_or_state(config_root):
    rendered = [roots.get_root(n) for n in _cluster_roots("aws")]
    assert len(rendered) >= 2
    assert len({r.render_path for r in rendered}) == len(rendered)
    assert len({r.state_prefix for r in rendered}) == len(rendered)


def test_cluster_inputs_come_only_from_their_own_dir(config_root):
    """The template dir is shared by every cluster; a tfvars there must not apply to all."""
    name = next(iter(_cluster_roots("gcp")))
    root = roots.get_root(name)
    assert roots._legacy_dirs(root) == []
    inputs = config_root / "terraform" / name
    inputs.mkdir(parents=True)
    (inputs / "terraform.tfvars").write_text('billing_account = "X"\n')
    dep = roots.render_root(name)
    assert (dep / "terraform.tfvars").resolve() == (inputs / "terraform.tfvars").resolve()


def test_operator_backend_hcl_still_wins_over_the_generated_prefix(tmp_path):
    (tmp_path / "climorc.backend.hcl").write_text('prefix = "a"\n')
    (tmp_path / "backend.hcl").write_text('prefix = "b"\n')
    cmd = terraform_init_cmd(tmp_path)
    assert cmd.index(f"-backend-config={tmp_path / 'climorc.backend.hcl'}") < cmd.index(
        f"-backend-config={tmp_path / 'backend.hcl'}"
    )


# --- fixed roots take their region inputs from clusters.yaml -------------------- #


def _auto(dep) -> str:
    path = dep / "climorc.auto.tfvars"
    return path.read_text() if path.exists() else ""


def test_bucket_sync_takes_its_aws_region_from_the_default_aws_cluster(config_root):
    auto = _auto(roots.render_root("bucket-sync"))
    assert re.search(r'^aws_region\s+= "xx-north-1"$', auto, re.MULTILINE), auto
    assert re.search(r'^project_id\s+= "my-gcp-project"$', auto, re.MULTILINE), auto


def test_workstations_cover_every_gcp_cluster_region(config_root):
    auto = _auto(roots.render_root("gcp-workstations"))
    assert '"xx-east1",' in auto and '"xx-west1",' in auto, auto


def test_an_operator_tfvars_value_is_not_overridden_by_a_derived_one(config_root):
    """*.auto.tfvars load after terraform.tfvars, so writing both would silently win."""
    inputs = config_root / "terraform" / "bucket-sync"
    inputs.mkdir(parents=True)
    (inputs / "terraform.tfvars").write_text('aws_region = "zz-south-9"\n')

    auto = _auto(roots.render_root("bucket-sync"))
    assert "aws_region" not in auto
    assert "project_id" in auto, "keys the operator leaves unset are still filled"


# --- the ParallelCluster API: one root per AWS region ----------------------------- #


def _api_roots():
    return {n: r for n, r in roots.roots().items() if n.startswith("aws-pcluster-api-")}


def test_one_pcluster_api_root_per_aws_cluster_region():
    """The API stack is per region, shared by every cluster there: never in a cluster's
    own state, which a cluster destroy would take with it."""
    import climorc.config

    regions = {c["region"] for c in climorc.config.settings.aws.cluster_configs.values() if c.get("region")}
    assert regions, "the example registry should define AWS clusters"
    assert {r.instance for r in _api_roots().values()} == regions
    assert set(_api_roots()) == {f"aws-pcluster-api-{r}" for r in regions}


def test_pcluster_api_root_renders_with_an_s3_key_and_its_region(config_root):
    name, root = next(iter(sorted(_api_roots().items())))
    dep = roots.render_root(name)
    assert dep == roots.workspace_root() / "roots" / "aws" / "terraform" / "pcluster-api" / root.instance
    # s3 takes an object key, not gcs's prefix.
    backend = (dep / "climorc.backend.hcl").read_text()
    assert f'key = "aws/pcluster-api/{root.instance}/terraform.tfstate"' in backend
    assert "prefix" not in backend.split("\n", 1)[1]
    assert f"-backend-config={dep / 'climorc.backend.hcl'}" in terraform_init_cmd(dep)
    assert re.search(rf'^aws_region\s+= "{root.instance}"$', _auto(dep), re.MULTILINE), _auto(dep)


def test_pcluster_api_creates_cluster_roles_but_only_attaches_climorcs_policies():
    """ParallelCluster always creates roles of its own (head node, compute, cleanup
    Lambda), so a cluster cannot deploy without IAM access; AWS scopes it to
    role/parallelcluster/*. The extra grant attaches only climorc's cesm-* policies."""
    text = (tool_root() / roots.PCLUSTER_API_TEMPLATE / "variables.tf").read_text()
    block = text[text.index('variable "enable_iam_admin_access"') :]
    assert re.search(r"default\s*=\s*true", block.split("}", 1)[0])
    main = (tool_root() / roots.PCLUSTER_API_TEMPLATE / "main.tf").read_text()
    assert ":role/parallelcluster/*" in main and ":policy/cesm-*" in main
    # Alarms carry the cluster's tags; CloudFormation needs explicit tag permission.
    assert '"cloudwatch:TagResource"' in main and ":alarm:cesm-*" in main
    assert '"iam:CreateRole"' not in main and 'Resource = "*"' not in main


def test_pcluster_versions_agree():
    """API stack, cluster and AMI must be the same ParallelCluster version, or a
    cluster create fails ('This AMI was created with X, but is trying to be used with Y')."""

    def default(path, var):
        text = (tool_root() / path).read_text()
        block = text[text.index(f'variable "{var}"') :].split("}", 1)[0]
        return re.search(r'default\s*=\s*"([^"]+)"', block).group(1)

    api = default(f"{roots.PCLUSTER_API_TEMPLATE}/variables.tf", "pcluster_version")
    cluster = default("aws/terraform/cesm-hpc/deployment-main.tf", "pcluster_version")
    ami = default("aws/bakery/cesm-hpc/cesm-slurm.pkr.hcl", "parallelcluster_version")
    assert api == cluster == ami, (api, cluster, ami)


# --- job history: one long-lived root per cloud ------------------------------------ #


@pytest.mark.parametrize("cloud", ["aws", "gcp"])
def test_job_history_root_lists_every_cluster_and_its_bucket(config_root, cloud):
    """The tables must cover every cluster in clusters.yaml, so a destroyed cluster's
    history stays queryable: the root is fed from the registry, not from what runs."""
    import climorc.config

    configs = getattr(climorc.config.settings, cloud).cluster_configs
    dep = roots.render_root(f"{cloud}-job-history")
    auto = _auto(dep)
    bucket_key = "s3_bucket" if cloud == "aws" else "gcs_bucket"
    for cfg in configs.values():
        assert f'"{cfg["cluster_name"]}"' in auto, auto
        assert f'"{cfg[bucket_key]}"' in auto, auto
    backend = (dep / "climorc.backend.hcl").read_text()
    if cloud == "aws":
        assert 'key = "aws/job-history/terraform.tfstate"' in backend
        assert re.search(r"^aws_region\s+= ", auto, re.MULTILINE)
    else:
        assert 'prefix = "gcp/job-history"' in backend
        assert re.search(r"^project_id\s+= ", auto, re.MULTILINE)


def test_job_history_tables_read_the_writers_layout():
    """The writer's paths (job_records.py) and the tables' must agree."""
    aws = (tool_root() / "aws/terraform/job-history/main.tf").read_text()
    gcp = (tool_root() / "gcp/terraform/job-history/main.tf").read_text()
    assert "/slurm/cluster=${each.value.cluster}/${local.tables[each.value.table].dir}/" in aws
    assert 'dir = "jobs"' in aws and 'dir = "node-events"' in aws
    assert "/slurm/cluster=${name}/jobs/*" in gcp and "/slurm/cluster=${name}/node-events/*" in gcp
    script = (tool_root() / "shared/scripts/job_records.py").read_text()
    assert '"{}/slurm/cluster={}".format' in script
    assert 'spool.write("jobs"' in script and 'spool.write("node-events"' in script


def test_job_history_event_columns_are_the_writers_keys():
    import importlib.util

    spec = importlib.util.spec_from_file_location("jr", tool_root() / "shared/scripts/job_records.py")
    jr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jr)
    keys = set(jr.EVENT_KEYS.values())
    for cloud in ("aws", "gcp"):
        text = (tool_root() / f"{cloud}/terraform/job-history/main.tf").read_text()
        block = text.split("event_columns = [" if cloud == "aws" else "event_schema = [", 1)[1].split("]", 1)[0]
        names = set(re.findall(r'name = "([a-z_]+)"', block)) - {"cluster"}
        assert names == keys, (cloud, names ^ keys)
