"""The short registry must produce exactly the infrastructure that is checked in.

This is the acceptance test for the minimal-config model: ``tests/data/clusters-minimal.yaml``
describes the same six clusters this repo carries as hand-written deployment roots,
inventories and blueprints, and every rendered file is compared against its committed
counterpart. If a derivation is wrong, a real cluster would be re-created — so the
comparison is against the files Terraform is already applying, not a snapshot of the
renderer's own output.

Comments and key order are ignored; values are not.
"""

import re
import subprocess

import pytest
import yaml

from climorc import registry, workspace
from climorc.utils.paths import tool_root

REPO = tool_root()
MINIMAL = yaml.safe_load((REPO / "tests" / "data" / "clusters-minimal.yaml").read_text())
PREFIX = MINIMAL["prefix"]

#: alias -> the deployment directory it must reproduce.
GCP_DEPLOYMENTS = {
    "euw4": "europe-west4-b-prod",
    "euw4-dev": "europe-west4-b-dev",
    "usc1": "us-central1-b-prod",
    "usc1-dev": "us-central1-b-dev",
    # A second cluster in an existing region, declaring `partitions:` directly rather
    # than a shape -- so the comparison covers both registry forms.
    "usc1a": "us-central1-a-prod",
}
AWS_DEPLOYMENTS = {"eun1": "eu-north-1b-prod", "eun1-dev": "eu-north-1b-dev"}

#: alias -> the inventory directory it must reproduce.
GCP_INVENTORIES = {
    "euw4": "euw4-prod",
    "euw4-dev": "euw4-dev",
    "usc1": "usc1-prod",
    "usc1-dev": "usc1-dev",
    "usc1a": "usc1a-prod",
}
AWS_INVENTORIES = {"eun1": "eun1-prod", "eun1-dev": "eun1-dev"}


@pytest.fixture(autouse=True)
def workspace_in_tmp(tmp_path, monkeypatch):
    """Render into a temp directory rather than the user's cache."""
    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path / "ws"))


def cfg_for(cloud: str, alias: str) -> dict:
    entry = MINIMAL[cloud]["clusters"][alias]
    if cloud == "gcp":
        return registry.normalize_gcp(alias, entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
    return registry.normalize_aws(alias, entry, prefix=PREFIX, profile=MINIMAL["aws"].get("profile", ""))


def hcl_pairs(text: str) -> dict:
    """``key = value`` pairs from a tfvars/backend file, ignoring comments and layout."""
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    pairs = {}
    for key, value in re.findall(r"^(\w+)\s*=\s*(\[[^\]]*\]|[^#\n]*)", body, re.MULTILINE):
        pairs[key] = re.sub(r"\s+", " ", value.strip().rstrip(","))
    return pairs


def golden_tfvars(path) -> dict:
    """The committed example root, as pairs.

    The tracked file is the ``.example``: real ``terraform.tfvars`` are gitignored, and
    the examples are what the repo guarantees to be org-neutral. ``{prefix}`` resolves
    the way climorc resolves it, and keys left empty in the example are documentation
    placeholders ("set your profile here"), not values to reproduce.
    """
    pairs = hcl_pairs(path.read_text().replace("{prefix}", PREFIX))
    return {k: v for k, v in pairs.items() if v not in ('""', "")}


def without_comment_lines(node):
    """Drop ``#`` lines from embedded shell so two scripts compare by behaviour."""
    if isinstance(node, dict):
        return {k: without_comment_lines(v) for k, v in node.items()}
    if isinstance(node, list):
        return [without_comment_lines(v) for v in node]
    if isinstance(node, str) and "\n" in node:
        return "".join(line + "\n" for line in node.splitlines() if not line.lstrip().startswith("#"))
    return node


def resolve_vars(node, variables: dict):
    """Substitute gcluster ``$(vars.x)`` references so two blueprints compare by value."""
    if isinstance(node, dict):
        return {k: resolve_vars(v, variables) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve_vars(v, variables) for v in node]
    if isinstance(node, str):
        # A string that is *only* a var reference resolves to the value itself, type
        # intact: `resume_timeout: $(vars.h4d_resume_timeout)` is the int 300, not "300".
        whole = re.fullmatch(r"\$\(vars\.(\w+)\)", node)
        if whole and whole.group(1) in variables:
            return variables[whole.group(1)]
        return re.sub(r"\$\(vars\.(\w+)\)", lambda m: str(variables.get(m.group(1), m.group(0))), node)
    return node


@pytest.mark.parametrize("alias,deployment", {**GCP_DEPLOYMENTS}.items())
def test_gcp_tfvars_and_backend_match_repo(alias, deployment):
    cfg = cfg_for("gcp", alias)
    rendered = workspace.render_deployment(cfg, prefix=PREFIX)
    committed = REPO / "gcp/terraform/cesm-hpc/deployments" / deployment

    assert hcl_pairs((rendered / "terraform.tfvars").read_text()) == golden_tfvars(
        committed / "terraform.tfvars.example"
    )
    assert hcl_pairs((rendered / "backend.tf").read_text()) == hcl_pairs((committed / "backend.tf").read_text())


@pytest.mark.parametrize("alias,deployment", AWS_DEPLOYMENTS.items())
def test_aws_tfvars_and_backend_match_repo(alias, deployment):
    cfg = cfg_for("aws", alias)
    rendered = workspace.render_deployment(cfg, prefix=PREFIX)
    committed = REPO / "aws/terraform/cesm-hpc/deployments" / deployment

    assert hcl_pairs((rendered / "terraform.tfvars").read_text()) == golden_tfvars(
        committed / "terraform.tfvars.example"
    )
    assert hcl_pairs((rendered / "backend.tf").read_text()) == hcl_pairs((committed / "backend.tf").read_text())


@pytest.mark.parametrize("alias,deployment", GCP_DEPLOYMENTS.items())
def test_gcp_blueprint_matches_repo(alias, deployment):
    """A rendered blueprint is the committed one, once $(vars.*) is resolved on both sides.

    ``usc1-dev``'s committed copy is missing one comment line that its three siblings
    carry — the kind of drift hand-copied 300-line files accumulate, and the reason
    this is generated. The test pins that as the *only* difference.
    """
    cfg = cfg_for("gcp", alias)
    rendered = workspace.render_blueprint(cfg)
    committed = yaml.safe_load(
        (REPO / "gcp/terraform/cesm-hpc/deployments" / deployment / "blueprints/cesm-slurm.yaml").read_text()
    )

    # The template lifts four literals (network, subnet, Lustre, backend prefix) into
    # vars, so it declares more than the hand-written blueprint; every var they share
    # must agree, and the resolved module wiring below proves the lifted ones do too.
    assert {k: v for k, v in rendered["vars"].items() if k in committed["vars"]} == committed["vars"]
    assert resolve_vars(rendered["terraform_backend_defaults"], rendered["vars"]) == resolve_vars(
        committed["terraform_backend_defaults"], committed["vars"]
    )

    ours = resolve_vars(rendered["deployment_groups"], rendered["vars"])
    theirs = resolve_vars(committed["deployment_groups"], committed["vars"])
    if alias == "usc1-dev":
        # The committed copy dropped a comment line from the controller startup script.
        # Pin it as comment-only drift: identical behaviour, divergent text.
        assert ours != theirs
        ours, theirs = without_comment_lines(ours), without_comment_lines(theirs)
    assert ours == theirs


@pytest.mark.parametrize("alias,inventory", GCP_INVENTORIES.items())
def test_gcp_inventory_matches_repo(alias, inventory):
    cfg = cfg_for("gcp", alias)
    rendered_path = workspace.render_inventory(cfg)
    committed_dir = REPO / "gcp/ansible/inventories" / inventory

    rendered = yaml.safe_load(rendered_path.read_text())
    committed = yaml.safe_load((committed_dir / "gcp_compute.yml.example").read_text())
    # The example ships a placeholder project; everything else must match. The IAP
    # ProxyCommand embeds that project as a literal, so normalise it there too.
    committed["projects"] = rendered["projects"]
    committed["compose"]["ansible_ssh_common_args"] = committed["compose"]["ansible_ssh_common_args"].replace(
        "<GCP_PROJECT_ID>", cfg["project"]
    )
    assert rendered == committed

    ours = yaml.safe_load((rendered_path.parent / "group_vars/all.yml").read_text())
    theirs = yaml.safe_load((committed_dir / "group_vars/all.yml").read_text())
    # group_vars templates the bucket through {{ prefix }}; the renderer knows it.
    theirs = {k: v.replace("{{ prefix }}", PREFIX) if isinstance(v, str) else v for k, v in theirs.items()}
    assert ours == theirs


@pytest.mark.parametrize("alias,inventory", AWS_INVENTORIES.items())
def test_aws_inventory_matches_repo(alias, inventory):
    cfg = cfg_for("aws", alias)
    rendered_path = workspace.render_inventory(cfg)
    committed_dir = REPO / "aws/ansible/inventories" / inventory

    assert yaml.safe_load(rendered_path.read_text()) == yaml.safe_load((committed_dir / "aws_ec2.yml").read_text())

    ours = yaml.safe_load((rendered_path.parent / "group_vars/all.yml").read_text())
    theirs = yaml.safe_load((committed_dir / "group_vars/all.yml").read_text())
    theirs = {k: v.replace("{{ prefix }}", PREFIX) if isinstance(v, str) else v for k, v in theirs.items()}
    assert ours == theirs


def test_rendered_root_reaches_the_shared_tree():
    """The relative sources Terraform resolves (``../../modules``) must land in the tool tree."""
    cfg = cfg_for("gcp", "euw4-dev")
    dep = workspace.render_deployment(cfg, prefix=PREFIX)
    assert (dep / "main.tf").resolve() == (REPO / "gcp/terraform/cesm-hpc/deployment-main.tf").resolve()
    assert (dep / "../../modules/cluster").resolve() == (REPO / "gcp/terraform/cesm-hpc/modules/cluster").resolve()
    assert (dep / "configs/config_batch.xml").resolve() == (
        REPO / "gcp/terraform/cesm-hpc/configs/config_batch_euw4.xml"
    ).resolve()


# ---------------------------------------------------------------------------
# Extension points. A renderer that emits a directory is a second, implicit schema
# for that directory: anything a deployment root needs has to be taught to it, and
# forgetting is silent -- the cluster just comes up missing something. These tests
# make the schema explicit and the omission loud.
# ---------------------------------------------------------------------------


def tracked_files(directory) -> set[str]:
    """Paths git tracks under a directory, relative to it."""
    out = subprocess.run(
        ["git", "ls-files", "-z", str(directory)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rel = directory.relative_to(REPO).as_posix() + "/"
    return {p[len(rel) :] for p in out.split("\0") if p}


@pytest.mark.parametrize(
    "cloud,alias,deployment",
    [("gcp", a, d) for a, d in GCP_DEPLOYMENTS.items()] + [("aws", a, d) for a, d in AWS_DEPLOYMENTS.items()],
)
def test_rendered_root_carries_every_tracked_file(cloud, alias, deployment):
    """Whatever a committed root tracks, the renderer must emit.

    This is the guard the ``patches/`` directory needed: a per-deployment file added
    to the repo but not to :func:`workspace.render_deployment` produces a rendered root
    that is quietly missing it, and nothing downstream errors -- ``deploy.sh`` simply
    finds no patches to apply and brings up a cluster running unpatched upstream code.
    """
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    cfg = cfg_for(cloud, alias)
    rendered = workspace.render_deployment(cfg, prefix=PREFIX)
    committed = REPO / cloud / "terraform/cesm-hpc/deployments" / deployment

    # The tracked example is documentation for the real, gitignored tfvars.
    expected = {f.replace("terraform.tfvars.example", "terraform.tfvars") for f in tracked_files(committed)}
    actual = {p.relative_to(rendered).as_posix() for p in rendered.rglob("*") if p.is_file() or p.is_symlink()}
    assert expected - actual == set(), f"renderer omits {sorted(expected - actual)}"


def test_blueprint_vars_override_template_and_derived_values():
    """`blueprint_vars` is the cluster layer's escape hatch, matching `tfvars` below it.

    Without it, giving one cluster a different Lustre tier means editing a shape
    template that every cluster of that shape shares -- the exact coupling the
    registry exists to remove.
    """
    entry = dict(MINIMAL["gcp"]["clusters"]["usc1-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["blueprint_vars"] = {"lustre_size_gib": 18000, "h4d_machine_type": "h4d-highmem-192"}
    cfg = registry.normalize_gcp("usc1-dev", entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
    rendered = workspace.render_blueprint(cfg)

    assert rendered["vars"]["lustre_size_gib"] == 18000
    assert rendered["vars"]["h4d_machine_type"] == "h4d-highmem-192"
    # Derived values still apply where not overridden.
    assert rendered["vars"]["deployment_name"] == cfg["cluster_name"]


def test_blueprint_vars_win_over_derived_values():
    """Applied last, so an operator can override a derived var too, not just a template one."""
    entry = dict(MINIMAL["gcp"]["clusters"]["usc1-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["blueprint_vars"] = {"controller_machine_type": "n2-standard-16"}
    cfg = registry.normalize_gcp("usc1-dev", entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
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

    entry = dict(MINIMAL["gcp"]["clusters"]["usc1-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    cfg = registry.normalize_gcp("usc1-dev", entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
    assert not (workspace.render_deployment(cfg, prefix=PREFIX) / "patches").exists()

    entry["patches"] = ["demo.patch"]
    cfg = registry.normalize_gcp("usc1-dev", entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
    dep = workspace.render_deployment(cfg, prefix=PREFIX)
    # deploy.sh reads <deployment>/patches/*.patch, so the link has to resolve.
    assert (dep / "patches/demo.patch").resolve() == (patches / "demo.patch").resolve()


def test_dropping_a_patch_from_the_registry_removes_it_from_the_rendered_root(tmp_path, monkeypatch):
    """Re-rendering must not leave a patch behind that the registry no longer names."""
    patches = fake_tool_tree(tmp_path, monkeypatch)
    (patches / "demo.patch").write_text("--- a\n+++ b\n")

    entry = dict(MINIMAL["gcp"]["clusters"]["usc1-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["patches"] = ["demo.patch"]
    cfg = registry.normalize_gcp("usc1-dev", entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
    workspace.render_deployment(cfg, prefix=PREFIX)

    del entry["patches"]
    cfg = registry.normalize_gcp("usc1-dev", entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
    assert not (workspace.render_deployment(cfg, prefix=PREFIX) / "patches").exists()


def test_naming_a_missing_patch_is_an_error(tmp_path, monkeypatch):
    """Loud, not silent: a typo'd patch name must not yield an unpatched cluster."""
    fake_tool_tree(tmp_path, monkeypatch)

    entry = dict(MINIMAL["gcp"]["clusters"]["usc1-dev"])
    entry.pop("patches", None)  # this test owns the patch set
    entry["patches"] = ["typo.patch"]
    cfg = registry.normalize_gcp("usc1-dev", entry, prefix=PREFIX, project=MINIMAL["gcp"]["project"])
    with pytest.raises(FileNotFoundError, match="typo.patch"):
        workspace.render_deployment(cfg, prefix=PREFIX)


# ---------------------------------------------------------------------------
# AWS sane defaults. The goal is that a new cluster needs its zone plus the values
# that are genuinely account-specific -- not a restatement of every convention.
# ---------------------------------------------------------------------------


def test_aws_entry_needs_only_a_zone_to_derive_a_working_cluster():
    """Zone in, a complete compute/naming configuration out."""
    cfg = registry.normalize_aws("eun1c-dev", {"zone": "eu-north-1c"}, prefix="acme", profile="acme")

    assert cfg["region"] == "eu-north-1"
    assert cfg["cluster_name"] == "cesm-eun1c-dev"
    # hpc7a.96xlarge is the AWS counterpart of h4d-standard-192: 192 cores + EFA.
    assert cfg["compute_instance_type"] == "hpc7a.96xlarge"
    assert cfg["tasks_per_node"] == 192
    assert cfg["compute_max_count"] == 5  # dev ceiling, mirroring GCP's
    assert cfg["project_name"] == "cesm-hpc-dev"
    assert cfg["key_name"] == "acme-cesm-parallelcluster"
    assert cfg["scripts_checksums_secret_name"] == "cesm-eun1c-dev-scripts-checksums"
    assert cfg["s3_bucket"] == "acme-model-data-eun1-dev"


def test_aws_availability_zone_is_emitted_not_just_derived():
    """`compute_az` used to be computed and then dropped, so every entry restated it."""
    cfg = registry.normalize_aws("eun1c", {"zone": "eu-north-1c"}, prefix="acme", profile="acme")
    values = workspace.aws_tfvars(cfg, prefix="acme")
    assert values["compute_availability_zone"] == "eu-north-1c"
    assert values["compute_max_count"] == 50  # prod ceiling


def test_aws_compute_type_is_settable_and_moves_tasks_per_node_with_it():
    """The instance type was unreachable from the registry: the root never declared it.

    Changing it has to move tasks-per-node too, or CESM would be told to place 192
    ranks on a 96-core node.
    """
    cfg = registry.normalize_aws(
        "eun1c-dev", {"zone": "eu-north-1c", "compute": "hpc7a.48xlarge"}, prefix="acme", profile="acme"
    )
    assert cfg["compute_instance_type"] == "hpc7a.48xlarge"
    assert cfg["tasks_per_node"] == 96
    assert workspace.aws_tfvars(cfg, prefix="acme")["compute_instance_type"] == "hpc7a.48xlarge"


def test_aws_tfvars_still_win_over_every_derived_value():
    """Deriving must not take away the override; a cluster predating a convention keeps its name."""
    cfg = registry.normalize_aws(
        "eun1c-dev",
        {"zone": "eu-north-1c", "tfvars": {"compute_instance_type": "hpc6a.48xlarge", "key_name": "legacy-key"}},
        prefix="acme",
        profile="acme",
    )
    values = workspace.aws_tfvars(cfg, prefix="acme")
    assert values["compute_instance_type"] == "hpc6a.48xlarge"
    assert values["key_name"] == "legacy-key"


def test_aws_unknown_instance_type_keeps_a_usable_tasks_per_node():
    """An unlisted type must not yield 0 or None; it falls back and can be set explicitly."""
    cfg = registry.normalize_aws("x", {"zone": "eu-north-1c", "compute": "c7i.48xlarge"}, prefix="a", profile="a")
    assert cfg["tasks_per_node"] == 192
    cfg = registry.normalize_aws(
        "x", {"zone": "eu-north-1c", "compute": "c7i.48xlarge", "tasks_per_node": 96}, prefix="a", profile="a"
    )
    assert cfg["tasks_per_node"] == 96


def test_rendered_gcp_inventory_composes_a_usable_iap_proxycommand():
    """The IAP ProxyCommand must be composed, not left to group_vars.

    `compose` values are Jinja *expressions*, so a quoted literal evaluates to the bare
    string ssh needs. The identical text in group_vars stays a literal *including* its
    outer quotes, and ssh then hands bash one quoted blob:

        /bin/bash: line 1: exec: gcloud compute start-iap-tunnel <host> 22 ...: not found

    That made `climorc gcp cluster configure` unable to reach ANY derived cluster over
    IAP. It went unnoticed because every configure until then used a committed
    inventory (an explicit registry entry), and because those committed
    `gcp_compute.yml` files are gitignored -- only the `.example` is tracked, and the
    example lacks the compose entry that makes the real ones work.
    """
    cfg = cfg_for("gcp", "euw4")
    compose = workspace._gcp_inventory(cfg)["compose"]
    args = compose["ansible_ssh_common_args"]

    # Project and zone must be literals: the plugin does not template this field, and
    # compose runs before group_vars load, so {{ gcp_project }} would not resolve.
    assert "{{" not in args
    assert f"--project={cfg['project']}" in args
    assert f"--zone={cfg['zone']}" in args
    assert "%h" in args, "the host placeholder must survive"

    # Shape check: the value is a Jinja expression whose result is the ssh option,
    # i.e. it is a quoted string literal, not bare text.
    assert args.startswith("'-o ProxyCommand=") and args.endswith("'")


def test_the_tracked_inventory_example_matches_what_is_rendered():
    """The `.example` is the only tracked inventory, so it must be usable as-is.

    The real `gcp_compute.yml` files are gitignored. When the example diverged from
    them, the render test compared against a template that would itself fail to
    connect -- which is how the ProxyCommand regression stayed green.
    """
    cfg = cfg_for("gcp", "euw4")
    rendered = workspace._gcp_inventory(cfg)
    example = yaml.safe_load((REPO / "gcp/ansible/inventories/euw4-prod/gcp_compute.yml.example").read_text())
    assert "ansible_ssh_common_args" in example.get("compose", {}), (
        "the tracked example must carry the IAP ProxyCommand, or a fresh checkout "
        "renders an inventory that cannot reach its controller"
    )
    assert set(example["compose"]) == set(rendered["compose"])


# --- a new region renders without dangling artefacts (#232 family) --------- #


def test_a_cluster_in_a_new_region_renders_no_dangling_symlinks(tmp_path, monkeypatch):
    """us-east1 has no config_batch_use1.xml, and nobody had created one.

    The renderer symlinked to it anyway, so a fresh region got a link pointing at
    nothing. Inert today only because GCP renders its CIME XML from templates -- but a
    dangling link in a rendered root is exactly the artefact nothing was checking.
    """
    from climorc import registry, workspace

    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path))
    cfg = registry.normalize_gcp(
        "use1-dev",
        {"zone": "us-east1-b", "partitions": {"h4d": {"default": True}}},
        prefix="p",
        project="proj",
    )
    assert cfg["config_batch"] == "config_batch_use1.xml"  # derived, and absent

    dep = workspace.render_deployment(cfg, prefix="p")
    dangling = [p for p in dep.rglob("*") if p.is_symlink() and not p.exists()]
    assert dangling == [], f"dangling symlinks in a rendered root: {dangling}"


def test_a_new_region_omits_config_batch_src_rather_than_pointing_at_nothing(tmp_path, monkeypatch):
    from climorc import registry, workspace

    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path))
    cfg = registry.normalize_gcp(
        "use1-dev",
        {"zone": "us-east1-b", "partitions": {"h4d": {"default": True}}},
        prefix="p",
        project="proj",
    )
    gv = workspace._gcp_group_vars(cfg)
    assert "config_batch_src" not in gv
    # The rendered path is what GCP actually uses, and it must still be driven.
    assert gv["cluster_partitions"]


def test_a_known_region_still_gets_its_regional_config(tmp_path, monkeypatch):
    """The omission must be scoped to 'the file is absent', not applied to everyone."""
    from climorc import registry, workspace

    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path))
    cfg = registry.normalize_gcp(
        "euw4-dev",
        {"zone": "europe-west4-b", "partitions": {"h4d": {"default": True}, "h3": {}, "c2d": {}}},
        prefix="p",
        project="proj",
    )
    gv = workspace._gcp_group_vars(cfg)
    assert gv["config_batch_src"].endswith("config_batch_euw4.xml")

    dep = workspace.render_deployment(cfg, prefix="p")
    link = dep / "configs" / "config_batch.xml"
    assert link.is_symlink() and link.exists()


def test_every_derived_cluster_renders_without_dangling_symlinks(tmp_path, monkeypatch):
    """Every cluster the short form can express must render clean, on both clouds."""
    import yaml as _yaml

    from climorc import registry, workspace

    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path))
    data = _yaml.safe_load((REPO / "tests/data/clusters-minimal.yaml").read_text())
    prefix = data.get("prefix", "myorg")

    for alias, entry in (data.get("gcp", {}).get("clusters") or {}).items():
        cfg = registry.normalize_gcp(alias, entry or {}, prefix=prefix, project="proj")
        dep = workspace.render_deployment(cfg, prefix=prefix)
        dangling = [p for p in dep.rglob("*") if p.is_symlink() and not p.exists()]
        assert dangling == [], f"gcp/{alias}: {dangling}"

    for alias, entry in (data.get("aws", {}).get("clusters") or {}).items():
        cfg = registry.normalize_aws(alias, entry or {}, prefix=prefix, profile="p")
        dep = workspace.render_deployment(cfg, prefix=prefix)
        dangling = [p for p in dep.rglob("*") if p.is_symlink() and not p.exists()]
        assert dangling == [], f"aws/{alias}: {dangling}"


# --- the shipped example must be what we tell people to write -------------- #


def test_the_shipped_example_uses_the_derived_form():
    """`clusters.yaml.example` is a fresh checkout's fallback and an adopter's
    starting point, so it has to be the form the docs and `clusters add` produce.

    It was written entirely in the legacy explicit schema — `deployment_dir`,
    `ansible_inventory`, `s3_bucket`, `compute_az`, no `zone` — so not one of its six
    entries was derivable. Copying it opted you out of derivation completely and
    inherited repo-relative deployment paths that only exist inside a checkout.
    """
    import yaml as _yaml

    from climorc import registry

    data = _yaml.safe_load((REPO / "clusters.yaml.example").read_text())
    entries = [
        (cloud, alias, entry or {})
        for cloud in ("gcp", "aws")
        for alias, entry in (data.get(cloud, {}).get("clusters") or {}).items()
    ]
    assert entries, "the example ships no clusters"
    for cloud, alias, entry in entries:
        assert registry.is_derivable(entry), f"{cloud}/{alias} is not derivable"


def test_the_shipped_example_expands_and_renders(tmp_path, monkeypatch):
    import yaml as _yaml

    from climorc import registry, workspace

    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path))
    data = _yaml.safe_load((REPO / "clusters.yaml.example").read_text())
    prefix = data.get("prefix", "myorg")
    project = data.get("gcp", {}).get("project", "proj")

    for alias, entry in (data.get("gcp", {}).get("clusters") or {}).items():
        cfg = registry.normalize_gcp(alias, entry or {}, prefix=prefix, project=project)
        dep = workspace.render_deployment(cfg, prefix=prefix)
        assert (dep / "blueprints" / "cesm-slurm.yaml").is_file()
        assert [p for p in dep.rglob("*") if p.is_symlink() and not p.exists()] == []

    for alias, entry in (data.get("aws", {}).get("clusters") or {}).items():
        cfg = registry.normalize_aws(alias, entry or {}, prefix=prefix, profile="p")
        dep = workspace.render_deployment(cfg, prefix=prefix)
        assert (dep / "terraform.tfvars").is_file()


def test_the_example_keeps_the_cluster_names_the_explicit_form_spelled_out():
    """Derivation must reproduce the names, or an adopter's first apply renames things."""
    import yaml as _yaml

    from climorc import registry

    data = _yaml.safe_load((REPO / "clusters.yaml.example").read_text())
    prefix = data.get("prefix", "myorg")
    expected = {
        "euw4": "cesm-euw4b",
        "euw4-dev": "cesm-euw4b-dev",
        "usc1": "cesm-usc1b",
        "usc1-dev": "cesm-usc1b-dev",
    }
    for alias, want in expected.items():
        entry = data["gcp"]["clusters"][alias]
        cfg = registry.normalize_gcp(alias, entry, prefix=prefix, project="proj")
        assert cfg["cluster_name"] == want
