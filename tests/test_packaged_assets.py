"""The built wheel must carry every asset the renderer can reach.

Every other test resolves assets through ``tool_root()`` while running from a source
checkout, where it returns the repo. That is a blind spot with real consequences: an
installed climorc reads the same paths under ``climorc/_assets``, and what lands there
is a hand-maintained ``force-include`` map in pyproject.toml. A directory left out of
that map is invisible from a checkout and fatal from a wheel.

It happened. ``extras/`` and ``patches/`` were both missing, so an installed climorc
could not render several of the example clusters while every test passed. So these
tests build a real wheel and use only what is inside it.
"""

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
import yaml

from climorc import registry, roots, workspace
from climorc.utils.paths import tool_root

REPO = tool_root()
FIXTURE = yaml.safe_load((REPO / "tests" / "data" / "clusters-fixture.yaml").read_text())
PREFIX = FIXTURE.get("prefix", "myorg")

#: Directories a registry entry can name a file *inside* (``extra_files:``,
#: ``patches:``). The renderer resolves the name against the tool tree and raises when
#: it is absent, so these have to ship whole — shipping "the ones currently used" would
#: put the next entry that names a sibling file back in the same hole.
NAMESPACE_DIRS = (
    "aws/terraform/cesm-hpc/extras",
    "gcp/terraform/cesm-hpc/extras",
    "gcp/terraform/cesm-hpc/patches",
)


@pytest.fixture(scope="session")
def wheel_assets(tmp_path_factory) -> Path:
    """Build the wheel and extract it; returns the packaged ``climorc/_assets`` root."""
    out = tmp_path_factory.mktemp("wheel")
    uv = shutil.which("uv")
    if not uv:  # pragma: no cover - environment without uv
        pytest.skip("uv is not on PATH, so the wheel cannot be built")
    build = subprocess.run(
        [uv, "build", "--wheel", "--out-dir", str(out)],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    if build.returncode != 0:  # pragma: no cover - build backend unavailable
        pytest.skip(f"could not build a wheel: {build.stderr.strip()}")
    wheels = list(out.glob("*.whl"))
    assert wheels, "uv build reported success but produced no wheel"
    extracted = out / "extracted"
    with zipfile.ZipFile(wheels[0]) as zf:
        zf.extractall(extracted)
    assets = extracted / "climorc" / "_assets"
    assert assets.is_dir(), "the wheel carries no climorc/_assets tree at all"
    return assets


@pytest.mark.parametrize("relative", NAMESPACE_DIRS)
def test_wheel_ships_every_file_a_registry_entry_can_name(wheel_assets, relative):
    """A file present in the checkout but not the wheel is a cluster that cannot render."""
    source = REPO / relative
    if not source.is_dir():  # pragma: no cover - directory retired upstream
        pytest.skip(f"{relative} does not exist in this checkout")
    expected = {p.name for p in source.iterdir() if p.is_file()}
    shipped = (
        {p.name for p in (wheel_assets / relative).iterdir() if p.is_file()}
        if (wheel_assets / relative).is_dir()
        else set()
    )
    assert expected <= shipped, f"{relative}: missing from the wheel: {sorted(expected - shipped)}"


@pytest.mark.parametrize(
    ("cloud", "alias"),
    [("gcp", a) for a in FIXTURE["gcp"]["clusters"]] + [("aws", a) for a in FIXTURE["aws"]["clusters"]],
)
def test_every_cluster_renders_from_the_packaged_assets(wheel_assets, tmp_path, monkeypatch, cloud, alias):
    """Render each cluster with the tool tree pointed at the wheel, not the checkout.

    This is the failure as a user meets it: ``deployment_dir()`` renders on demand, so a
    missing asset breaks ``cluster deploy``/``destroy``/``configure`` too, not just
    ``clusters render``.
    """
    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setattr(workspace, "tool_root", lambda: wheel_assets)

    entry = FIXTURE[cloud]["clusters"][alias]
    if cloud == "gcp":
        cfg = registry.normalize_gcp(alias, entry, prefix=PREFIX, project=FIXTURE["gcp"]["project"])
    else:
        cfg = registry.normalize_aws(alias, entry, prefix=PREFIX, profile=FIXTURE["aws"].get("profile", ""))

    dep = workspace.render_deployment(cfg, prefix=PREFIX)

    assert (dep / "terraform.tfvars").is_file()
    assert (dep / "backend.tf").is_file()
    for name in entry.get("extra_files") or []:
        assert (dep / name).exists(), f"{alias}: extra file {name} did not reach the rendered root"
    for name in entry.get("patches") or []:
        assert (dep / "patches" / name).exists(), f"{alias}: patch {name} did not reach the rendered root"


def test_each_cloud_cime_template_dir_ships_in_the_wheel():
    """force-include is hand-maintained: a new asset dir that is not listed simply
    vanishes from an installed climorc, and the failure is silent until a render.

    config_machines.xml.j2 moved out of the shared role into each cloud's own tree
    (#228), so both new directories must be listed.
    """
    import tomllib

    root = Path(__file__).resolve().parents[1]
    cfg = tomllib.loads((root / "pyproject.toml").read_text())
    included = cfg["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    for cloud in ("aws", "gcp"):
        src = f"{cloud}/ansible/templates"
        assert src in included, f"{src} missing from force-include -- it will not ship"
        assert (root / src / "cime" / "config_machines.xml.j2").is_file()


@pytest.mark.parametrize("name", sorted(roots.roots()))
def test_every_hand_applied_root_renders_from_the_packaged_assets(wheel_assets, tmp_path, monkeypatch, name):
    """`climorc tf` renders from the tool tree too, so each root must ship whole.

    Checks the root's own .tf files and every directory a relative ``source`` reaches,
    resolved from the rendered root exactly as Terraform will resolve it.
    """
    path = roots.get_root(name).path
    expected = {p.name for p in (REPO / path).glob("*.tf")}
    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setattr(roots, "tool_root", lambda: wheel_assets)

    dep = roots.render_root(name)

    assert expected <= {p.name for p in dep.glob("*.tf")}, f"{name}: .tf files missing from the wheel"
    for tf in dep.glob("*.tf"):
        for rel in roots._SOURCE_RE.findall(tf.read_text()):
            assert (dep / rel / "main.tf").is_file(), f"{name}: module {rel} is not in the wheel"
    # Nothing an operator left in a checkout may ship with the tool.
    shipped = wheel_assets / path
    assert not list(shipped.glob("*.tfvars")) and not (shipped / ".terraform").exists()


def test_wheel_ships_the_ansible_collection_requirements(wheel_assets):
    """`cluster configure` installs the collections from this file; without it an
    installed climorc cannot configure any cluster."""
    from climorc.utils.galaxy import REQUIREMENTS

    assert (wheel_assets / REQUIREMENTS).is_file()


def test_gcp_image_ships_no_static_hostname():
    """#4: a baked packer-<uuid> hostname makes slurm-gcp's node setup race the guest
    agent's rename, and a node that loses aborts setup and is NODE_FAILed."""
    from climorc.utils.paths import tool_root

    hcl = (tool_root() / "gcp" / "bakery" / "cesm-hpc" / "cesm-slurm.pkr.hcl").read_text()
    cleanup = hcl[hcl.index("Phase 8: Cleanup") :]
    assert "truncate -s 0 /etc/hostname" in cleanup
    assert "test ! -s /etc/hostname" in cleanup
