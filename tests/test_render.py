"""Rendering a registry into deployment roots and inventories.

The acceptance test is a snapshot: ``tests/data/clusters-fixture.yaml`` (a fictional
registry that exercises every form the renderer supports) is rendered, and every file
and symlink is compared with ``tests/snapshots/``. A change to rendering therefore
shows up as a reviewable diff of the snapshot, and an unintended one fails here.

Refresh after an intended change, then review the diff before committing it:

    UPDATE_SNAPSHOTS=1 uv run pytest tests/test_render.py
"""

import os
import shutil

import pytest
import yaml

from climorc import registry, workspace
from climorc.exceptions import ClimorcError
from climorc.utils.paths import tool_root

REPO = tool_root()
FIXTURE = yaml.safe_load((REPO / "tests" / "data" / "clusters-fixture.yaml").read_text())
PREFIX = FIXTURE.get("prefix", "myorg")
SNAPSHOTS = REPO / "tests" / "snapshots"
SYMLINKS = SNAPSHOTS / "symlinks.txt"

CLUSTERS = [(cloud, alias) for cloud in ("gcp", "aws") for alias in FIXTURE[cloud]["clusters"]]


@pytest.fixture(autouse=True)
def workspace_in_tmp(tmp_path, monkeypatch):
    """Render into a temp directory rather than the user's cache."""
    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path / "ws"))


def cfg_for(cloud: str, alias: str, entry: dict | None = None) -> dict:
    entry = FIXTURE[cloud]["clusters"][alias] if entry is None else entry
    if cloud == "gcp":
        return registry.normalize_gcp(alias, entry, prefix=PREFIX, project=FIXTURE["gcp"]["project"])
    profile = FIXTURE["aws"].get("profile", "")
    if alias not in FIXTURE["aws"]["clusters"] or entry is not FIXTURE["aws"]["clusters"][alias]:
        return registry.normalize_aws(alias, entry, prefix=PREFIX, profile=profile)
    # A fixture cluster is normalized with its siblings, as settings.aws.cluster_configs
    # does: a second cluster in an account reuses the first one's resources.
    every = {
        a: registry.normalize_aws(a, e, prefix=PREFIX, profile=profile) for a, e in FIXTURE["aws"]["clusters"].items()
    }
    return registry.share_account_resources(every)[alias]


def render_all(root) -> tuple[dict[str, str], list[str]]:
    """Render every fixture cluster; return {relative path: text} and the symlink lines.

    Paths are relative to the workspace, so a deployment root lands at
    ``<cloud>/deployments/<alias>/`` and an inventory at ``<cloud>/inventories/<alias>/``,
    the layout the snapshot mirrors. A symlink is recorded as ``path -> target`` rather
    than copied: its target is relative to the workspace and would dangle in the repo.
    """
    for cloud, alias in CLUSTERS:
        cfg = cfg_for(cloud, alias)
        workspace.render_deployment(cfg, prefix=PREFIX)
        workspace.render_inventory(cfg)
    files, links = {}, []
    for cloud in ("gcp", "aws"):
        for kind in ("deployments", "inventories"):
            base = root / cloud / kind
            for p in sorted(base.rglob("*")):
                rel = p.relative_to(root).as_posix()
                if p.is_symlink():
                    links.append(f"{rel} -> {os.readlink(p)}")
                elif p.is_file():
                    files[rel] = p.read_text()
    return files, sorted(links)


def committed_snapshot() -> tuple[dict[str, str], list[str]]:
    files = {
        p.relative_to(SNAPSHOTS).as_posix(): p.read_text()
        for p in sorted(SNAPSHOTS.rglob("*"))
        if p.is_file() and p != SYMLINKS
    }
    links = SYMLINKS.read_text().splitlines() if SYMLINKS.exists() else []
    return files, links


def test_rendering_matches_the_snapshot(tmp_path):
    """Every rendered file and symlink, for every fixture cluster, is the committed one."""
    root = tmp_path / "ws"
    files, links = render_all(root)

    if os.environ.get("UPDATE_SNAPSHOTS"):
        shutil.rmtree(SNAPSHOTS, ignore_errors=True)
        for rel, text in files.items():
            (SNAPSHOTS / rel).parent.mkdir(parents=True, exist_ok=True)
            (SNAPSHOTS / rel).write_text(text)
        SYMLINKS.write_text("".join(f"{line}\n" for line in links))
        pytest.skip("snapshot refreshed; review `git diff tests/snapshots` before committing")

    want_files, want_links = committed_snapshot()
    assert sorted(files) == sorted(want_files), "the set of rendered files changed"
    for rel, text in files.items():
        assert text == want_files[rel], f"{rel} differs from tests/snapshots/{rel}"
    assert links == want_links, "the rendered symlinks changed (tests/snapshots/symlinks.txt)"


def test_the_snapshot_has_no_dangling_symlinks(tmp_path):
    """Each recorded link must resolve inside a real render, on both clouds."""
    root = tmp_path / "ws"
    render_all(root)
    dangling = [p for p in root.rglob("*") if p.is_symlink() and not p.exists()]
    assert dangling == [], f"dangling symlinks in a rendered root: {dangling}"


def test_rendered_root_reaches_the_shared_tree():
    """The relative sources Terraform resolves (``../../modules``) must land in the tool tree."""
    dep = workspace.render_deployment(cfg_for("gcp", "alpha-dev"), prefix=PREFIX)
    assert (dep / "main.tf").resolve() == (REPO / "gcp/terraform/cesm-hpc/deployment-main.tf").resolve()
    assert (dep / "../../modules/cluster").resolve() == (REPO / "gcp/terraform/cesm-hpc/modules/cluster").resolve()


def test_blueprint_vars_override_template_and_derived_values():
    """`blueprint_vars` is the cluster layer's escape hatch, matching `tfvars` below it.

    Without it, giving one cluster a different Lustre tier means editing a shape
    template that every cluster of that shape shares -- the exact coupling the
    registry exists to remove.
    """
    entry = dict(FIXTURE["gcp"]["clusters"]["beta-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["blueprint_vars"] = {"lustre_size_gib": 18000, "h4d_machine_type": "h4d-highmem-192"}
    cfg = cfg_for("gcp", "beta-dev", entry)
    rendered = workspace.render_blueprint(cfg)

    assert rendered["vars"]["lustre_size_gib"] == 18000
    assert rendered["vars"]["h4d_machine_type"] == "h4d-highmem-192"
    # Derived values still apply where not overridden.
    assert rendered["vars"]["deployment_name"] == cfg["cluster_name"]


def test_blueprint_vars_win_over_derived_values():
    """Applied last, so an operator can override a derived var too, not just a template one."""
    entry = dict(FIXTURE["gcp"]["clusters"]["beta-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["blueprint_vars"] = {"controller_machine_type": "n2-standard-16"}
    cfg = cfg_for("gcp", "beta-dev", entry)
    assert workspace.render_blueprint(cfg)["vars"]["controller_machine_type"] == "n2-standard-16"


def fake_tool_tree(tmp_path, monkeypatch):
    """A tool tree whose patches/ we control, with everything else linked to the real one.

    Rendering reads templates and shared modules from the tool tree, so a bare temp
    directory is not enough — only the patch set is faked.
    """
    fake = tmp_path / "tool"
    cesm = fake / "gcp" / "terraform" / "cesm-hpc"
    cesm.mkdir(parents=True)
    real = REPO / "gcp" / "terraform" / "cesm-hpc"
    for name in ("blueprints", "configs", "modules", "extras", "deployment-main.tf", "deploy.sh"):
        if (real / name).exists():
            (cesm / name).symlink_to(real / name)
    (cesm / "patches").mkdir()
    monkeypatch.setattr(workspace, "tool_root", lambda: fake)
    return cesm / "patches"


def test_patches_are_opt_in_per_cluster(tmp_path, monkeypatch):
    """A cluster gets only the vendored slurm-gcp patches its entry names."""
    patches = fake_tool_tree(tmp_path, monkeypatch)
    (patches / "demo.patch").write_text("--- a\n+++ b\n")

    entry = dict(FIXTURE["gcp"]["clusters"]["beta-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    cfg = cfg_for("gcp", "beta-dev", entry)
    assert not (workspace.render_deployment(cfg, prefix=PREFIX) / "patches").exists()

    entry["patches"] = ["demo.patch"]
    cfg = cfg_for("gcp", "beta-dev", entry)
    dep = workspace.render_deployment(cfg, prefix=PREFIX)
    # deploy.sh reads <deployment>/patches/*.patch, so the link has to resolve.
    assert (dep / "patches/demo.patch").resolve() == (patches / "demo.patch").resolve()


def test_dropping_a_patch_from_the_registry_removes_it_from_the_rendered_root(tmp_path, monkeypatch):
    """Re-rendering must not leave a patch behind that the registry no longer names."""
    patches = fake_tool_tree(tmp_path, monkeypatch)
    (patches / "demo.patch").write_text("--- a\n+++ b\n")

    entry = dict(FIXTURE["gcp"]["clusters"]["beta-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["patches"] = ["demo.patch"]
    cfg = cfg_for("gcp", "beta-dev", entry)
    workspace.render_deployment(cfg, prefix=PREFIX)

    del entry["patches"]
    cfg = cfg_for("gcp", "beta-dev", entry)
    assert not (workspace.render_deployment(cfg, prefix=PREFIX) / "patches").exists()


def test_naming_a_missing_patch_is_an_error(tmp_path, monkeypatch):
    """Loud, not silent: a typo'd patch name must not yield an unpatched cluster."""
    fake_tool_tree(tmp_path, monkeypatch)

    entry = dict(FIXTURE["gcp"]["clusters"]["beta-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["patches"] = ["typo.patch"]
    cfg = cfg_for("gcp", "beta-dev", entry)
    with pytest.raises(FileNotFoundError, match="typo.patch"):
        workspace.render_deployment(cfg, prefix=PREFIX)


def test_extra_files_are_linked_by_name_and_dropped_when_unnamed(tmp_path, monkeypatch):
    """`extra_files:` links a named file from extras/ (e.g. a one-time moved.tf)."""
    fake_tool_tree(tmp_path, monkeypatch)
    extras = tmp_path / "tool" / "gcp" / "terraform" / "cesm-hpc" / "extras"
    extras.unlink()  # the fake tree links the real extras/; this test owns its own
    extras.mkdir()
    (extras / "moved.tf").write_text("moved {\n  from = a.b\n  to   = c.d\n}\n")

    entry = dict(FIXTURE["gcp"]["clusters"]["beta-dev"])
    entry.pop("patches", None)
    dep = workspace.render_deployment(cfg_for("gcp", "beta-dev", {**entry, "extra_files": ["moved.tf"]}), prefix=PREFIX)
    assert (dep / "moved.tf").resolve() == (extras / "moved.tf").resolve()

    dep = workspace.render_deployment(cfg_for("gcp", "beta-dev", entry), prefix=PREFIX)
    assert not (dep / "moved.tf").exists(), "a file the entry no longer names must not linger"


def test_naming_a_missing_extra_file_is_an_error():
    """Loud, not silent: a root missing its moved block would plan destroy + create."""
    entry = {**FIXTURE["gcp"]["clusters"]["alpha"], "extra_files": ["nope.tf"]}
    with pytest.raises(FileNotFoundError, match="nope.tf"):
        workspace.render_deployment(cfg_for("gcp", "alpha", entry), prefix=PREFIX)


# ---------------------------------------------------------------------------
# AWS sane defaults. The goal is that a new cluster needs its zone plus the values
# that are genuinely account-specific -- not a restatement of every convention.
# ---------------------------------------------------------------------------


def test_aws_entry_needs_only_a_zone_to_derive_a_working_cluster():
    """Zone in, a complete compute/naming configuration out."""
    cfg = registry.normalize_aws(
        "xxn1c-dev", {"zone": "xx-north-1c", "compute": "hpc7a.96xlarge"}, prefix="acme", profile="acme"
    )

    assert cfg["region"] == "xx-north-1"
    assert cfg["cluster_name"] == "cesm-xxn1c-dev"
    assert cfg["compute_instance_type"] == "hpc7a.96xlarge"
    assert cfg["tasks_per_node"] == 192  # from machines.AWS_FAMILIES
    assert cfg["aws_queues"][0]["max_count"] == 5  # dev ceiling, mirroring GCP's
    assert cfg["partitions"] == ["hpc7a-96xl"]  # `compute:` is a one-queue shorthand
    assert cfg["project_name"] == "cesm-hpc-dev"
    assert cfg["key_name"] == ""  # keyless: SSM only, no key pair to create
    assert cfg["scripts_checksums_secret_name"] == "cesm-xxn1c-dev-scripts-checksums"
    assert cfg["s3_bucket"] == "acme-model-data-xxn1-dev"


def test_aws_availability_zone_is_emitted_not_just_derived():
    """`compute_az` used to be computed and then dropped, so every entry restated it."""
    cfg = registry.normalize_aws(
        "xxn1c", {"zone": "xx-north-1c", "compute": "hpc7a.96xlarge"}, prefix="acme", profile="acme"
    )
    values = workspace.aws_tfvars(cfg, prefix="acme")
    assert values["compute_availability_zone"] == "xx-north-1c"
    assert values["compute_queues"][0]["max_count"] == 50  # prod ceiling


def test_aws_compute_type_is_settable_and_moves_tasks_per_node_with_it():
    """The instance type was unreachable from the registry: the root never declared it.

    Changing it has to move tasks-per-node too, or CESM would be told to place 192
    ranks on a 96-core node.
    """
    cfg = registry.normalize_aws(
        "xxn1c-dev", {"zone": "xx-north-1c", "compute": "hpc7a.48xlarge"}, prefix="acme", profile="acme"
    )
    assert cfg["compute_instance_type"] == "hpc7a.48xlarge"
    assert cfg["tasks_per_node"] == 96
    assert workspace.aws_tfvars(cfg, prefix="acme")["compute_queues"][0]["instance_type"] == "hpc7a.48xlarge"


def test_aws_tfvars_still_win_over_every_derived_value():
    """Deriving must not take away the override; a cluster predating a convention keeps its name."""
    cfg = registry.normalize_aws(
        "xxn1c-dev",
        {
            "zone": "xx-north-1c",
            "compute": "hpc7a.96xlarge",
            "tfvars": {"cluster_name": "legacy-name", "key_name": "legacy-key"},
        },
        prefix="acme",
        profile="acme",
    )
    values = workspace.aws_tfvars(cfg, prefix="acme")
    assert values["cluster_name"] == "legacy-name"
    assert values["key_name"] == "legacy-key"


def test_aws_compute_type_has_no_default():
    """Which type to run is the operator's capacity/cost choice, not climorc's."""
    with pytest.raises(ClimorcError, match="partitions:"):
        registry.normalize_aws("x", {"zone": "xx-north-1c"}, prefix="a", profile="a")


@pytest.mark.parametrize(
    ("entry", "match"),
    [
        ({"compute": "hpc7a.96xlarge", "partitions": ["hpc6a.48xlarge"]}, "keep one"),
        ({"partitions": {"prod": {}}}, "needs a `type:`"),
        ({"partitions": {"hpc7a.96xlarge": {"typo": 1}}}, "unknown key"),
        ({"partitions": {"Bad_Name": {"type": "hpc7a.96xlarge"}}}, "not a valid queue name"),
        ({"partitions": ["hpc7a.96xlarge"], "default_partition": "nope"}, "is not one of"),
        ({"partitions": ["m7a.large"]}, "how many cores"),
    ],
)
def test_aws_partitions_are_validated(entry, match):
    with pytest.raises(ClimorcError, match=match):
        registry.normalize_aws("x", {"zone": "xx-north-1c", **entry}, prefix="a", profile="a")


def test_aws_partitions_mirror_gcp():
    """Same form as GCP: a list or a mapping; the default goes first; nodes per queue."""
    entry = {
        "zone": "xx-north-1c",
        "partitions": {"hpc6a.48xlarge": {"max_nodes": 7}, "big": {"type": "hpc7a.96xlarge", "default": True}},
        "nodes": 20,
    }
    cfg = registry.normalize_aws("x", entry, prefix="a", profile="a")
    assert [(q["name"], q["max_count"], q["default"]) for q in cfg["aws_queues"]] == [
        ("big", 20, True),
        ("hpc6a-48xl", 7, False),
    ]
    assert cfg["default_partition"] == "big" and cfg["tasks_per_node"] == 192


def test_aws_unknown_instance_type_needs_an_explicit_tasks_per_node():
    """A guessed rank count is the #223 failure, so an untabulated type is an error."""
    with pytest.raises(ClimorcError, match="tasks_per_node"):
        registry.normalize_aws("x", {"zone": "xx-north-1c", "compute": "c7i.48xlarge"}, prefix="a", profile="a")
    cfg = registry.normalize_aws(
        "x", {"zone": "xx-north-1c", "compute": "c7i.48xlarge", "tasks_per_node": 96}, prefix="a", profile="a"
    )
    assert cfg["tasks_per_node"] == 96


# --- the CIME batch XML: rendered on GCP, a file only when named ------------ #


def _gcp(entry: dict) -> dict:
    return registry.normalize_gcp("c-dev", {"zone": "xx-west1-b", **entry}, prefix="p", project="proj")


def test_a_gcp_cluster_names_no_batch_file_and_renders_no_link(tmp_path):
    """GCP renders config_batch.xml from the partitions, so a derived cluster neither
    derives a file name nor links one -- in particular, no link pointing at nothing."""
    cfg = _gcp({"partitions": {"h4d": {"default": True}}})
    assert cfg["config_batch"] is None

    dep = workspace.render_deployment(cfg, prefix="p")
    assert not (dep / "configs" / "config_batch.xml").exists()
    assert [p for p in dep.rglob("*") if p.is_symlink() and not p.exists()] == []

    gv = workspace._gcp_group_vars(cfg)
    assert "config_batch_src" not in gv
    assert gv["cluster_partitions"], "the rendered path is what GCP uses, and must be driven"


def test_a_named_batch_file_is_linked_and_passed_to_the_copy_path(tmp_path, monkeypatch):
    """The escape hatch: an entry may name its own file for the role's verbatim copy."""
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "my_batch.xml").write_text("<config_batch/>")
    monkeypatch.setattr(workspace, "_gcp_configs_dir", lambda: configs)

    cfg = _gcp({"partitions": {"h4d": {"default": True}}, "config_batch": "my_batch.xml"})
    assert workspace._gcp_group_vars(cfg)["config_batch_src"].endswith("/my_batch.xml")


def test_a_named_but_missing_gcp_batch_file_is_not_linked():
    cfg = _gcp({"partitions": {"h4d": {"default": True}}, "config_batch": "nope.xml"})
    dep = workspace.render_deployment(cfg, prefix="p")
    assert not (dep / "configs" / "config_batch.xml").is_symlink()
    assert "config_batch_src" not in workspace._gcp_group_vars(cfg)


def test_an_aws_cluster_is_keyless_unless_its_entry_names_a_key():
    """Access is SSM; a key pair is only for a cluster created with one (and pinned)."""
    from climorc import registry, workspace

    keyless = registry.normalize_aws(
        "k-dev", {"zone": "xx-north-1c", "partitions": ["hpc7a.96xlarge"]}, prefix="acme", profile="p"
    )
    values = workspace.aws_tfvars(keyless, prefix="acme")
    assert "key_name" not in values and values["create_key_pair"] is False

    keyed = registry.normalize_aws(
        "k",
        {"zone": "xx-north-1c", "partitions": ["hpc7a.96xlarge"], "key_name": "old-key"},
        prefix="acme",
        profile="p",
    )
    values = workspace.aws_tfvars(keyed, prefix="acme")
    assert values["key_name"] == "old-key" and "create_key_pair" not in values


def test_the_cluster_config_has_no_ssh_block_without_a_key():
    from climorc.utils.paths import tool_root

    text = (tool_root() / "aws/terraform/cesm-hpc/templates/cluster-config.yaml.tftpl").read_text()
    assert '%{ if key_name != "" ~}\n  Ssh:\n    KeyName: ${key_name}\n%{ endif ~}' in text


def test_root_volumes_default_to_at_least_the_amis_own():
    """ParallelCluster rejects a root volume smaller than the AMI's ('Root volume size 50
    GiB must be equal or greater than the volume size of the AMI: 100 GiB'), so a new
    cluster on our AMI must not need a tfvars override to deploy."""
    import re

    from climorc.utils.paths import tool_root

    pkr = (tool_root() / "aws/bakery/cesm-hpc/cesm-slurm.pkr.hcl").read_text()
    ami_gb = int(re.search(r"^\s*volume_size\s*=\s*(\d+)", pkr, re.MULTILINE).group(1))
    for path in ("aws/terraform/cesm-hpc/deployment-main.tf", "aws/terraform/cesm-hpc/modules/cluster/variables.tf"):
        text = (tool_root() / path).read_text()
        for var in ("compute_root_volume_size", "head_node_root_volume_size"):
            if f'variable "{var}"' not in text:
                continue
            block = text[text.index(f'variable "{var}"') :].split("}", 1)[0]
            assert int(re.search(r"default\s*=\s*(\d+)", block).group(1)) >= ami_gb, (path, var)


def test_gcp_dev_clusters_boot_the_test_family_and_prod_the_promoted_one():
    """Prod instance templates follow their family: every new node boots its newest
    image, so an untested build there would reach prod's next node."""
    from climorc import registry

    def family(alias, entry):
        base = {"zone": "xx-west1-b", "partitions": {"h4d": {"default": True}}}
        return registry.normalize_gcp(alias, {**base, **entry}, prefix="acme", project="p")["image_family"]

    assert family("k", {}) == "cesm-slurm-rocky9"
    assert family("k-dev", {}) == "cesm-slurm-rocky9-test"
    assert family("k-dev", {"image_family": "pinned"}) == "pinned"


@pytest.mark.parametrize("alias", [a for c, a in CLUSTERS if c == "gcp"])
def test_gcp_labels_every_labelled_module_but_never_touch_the_controller_template(alias):
    """Labels name a resource's cluster and component (docs/cost.md#labels), but the
    controller's are part of its instance template: changing them replaces the
    controller of a running cluster. The Toolkit's `ghpc_deployment` names it instead."""
    cfg = cfg_for("gcp", alias)
    bp = workspace.render_blueprint(cfg)
    assert bp["vars"]["labels"] == {"environment": cfg["environment"]}
    modules = [m for g in bp["deployment_groups"] for m in g["modules"]]
    for m in modules:
        labels = (m.get("settings") or {}).get("labels")
        if m["source"].endswith("schedmd-slurm-gcp-v6-controller"):
            assert labels is None, "a controller label replaces the running controller"
        elif m["source"].endswith(("schedmd-slurm-gcp-v6-nodeset", "managed-lustre")):
            assert labels["cluster"] == cfg["cluster_name"] and labels["component"] in ("compute", "storage")
