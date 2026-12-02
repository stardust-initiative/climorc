"""Path resolution: where the *tool* lives vs. where the *user's config* lives.

These are two different roots, and conflating them is what made climorc only
usable from inside its own checkout:

``tool_root()``
    Assets that ship with climorc — the Packer bakeries, the Ansible playbooks,
    ``shared/scripts``, ``pyproject.toml`` (the tool-version floors ``doctor``
    reads). Anchored on this package's location, so it is correct however
    climorc was invoked.

``project_root()``
    The user's configuration — ``.env``, ``clusters.yaml``, ``bucket-sync.yaml``,
    and the Terraform deployment dirs / Ansible inventories those registries
    point at. Anchored on the **invocation context**, so a config directory that
    is not the climorc checkout is actually found, and falling back to the per-user
    ``~/.config/climorc`` so that no directory (or repo) is needed at all.

In a single-checkout install (clone climorc, run from it) the two resolve to the
same directory, which is why the distinction was invisible until config moved
out into its own repo.
"""

import os
import shutil
import sys
from pathlib import Path

from climorc.exceptions import ClimorcError

#: Files that mark a directory as a climorc project (config) root. Any one is
#: enough — a config repo may carry only a registry, or only a ``.env``.
CONFIG_MARKERS = ("clusters.yaml", "bucket-sync.yaml", ".env")


def tool_root() -> Path:
    """Absolute path to the tree holding climorc's own assets.

    An installed wheel carries the Terraform roots, Ansible playbooks, Packer bakeries
    and shared scripts under ``climorc/_assets`` (see the force-include in
    pyproject.toml), so that directory wins when it exists. In a source checkout it
    does not, and the nearest ancestor holding ``pyproject.toml`` is the tree.

    Either way the layout below the root is identical, which is what lets the same code
    run from a checkout and from ``uv tool install climorc``.
    """
    packaged = Path(__file__).resolve().parents[1] / "_assets"
    if (packaged / "pyproject.toml").is_file():
        return packaged
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    return Path(__file__).resolve().parent.parent


def project_root() -> Path:
    """Absolute path to the user's config root.

    Resolution order:

    1. ``$CLIMORC_HOME`` — explicit, wins outright.
    2. The nearest ancestor of the **current directory** holding any of
       :data:`CONFIG_MARKERS` — a config repo you are standing in.
    3. :func:`user_config_dir` (``~/.config/climorc``), when it holds a marker —
       the per-user home ``climorc init`` creates, so no repo is needed at all.
    4. :func:`tool_root` — the single-checkout case, where the climorc tree is
       also the config tree.
    """
    return located_root() or tool_root()


def located_root() -> Path | None:
    """The config root the user actually has (steps 1-3 of :func:`project_root`).

    ``None`` means there is none: climorc is running on its bundled examples. Code that
    *writes* config uses this rather than :func:`project_root`, because the fallback
    there is climorc's own tree -- for an installed climorc that is site-packages, the
    last place a user's registry should land.
    """
    home = os.environ.get("CLIMORC_HOME")
    if home:
        return Path(home).expanduser().resolve()

    cwd = Path.cwd().resolve()
    for parent in (cwd, *cwd.parents):
        if _has_marker(parent):
            return parent

    user = user_config_dir()
    if _has_marker(user):
        return user
    return None


def writable_root() -> Path:
    """Where climorc writes config it generates: the located root, else the user home."""
    return located_root() or user_config_dir()


def _has_marker(directory: Path) -> bool:
    return any((directory / marker).is_file() for marker in CONFIG_MARKERS)


def user_config_dir() -> Path:
    """Per-user config directory (``$CLIMORC_CONFIG_DIR``, else ``~/.config/climorc``).

    Where ``climorc clusters discover --save`` puts a registry. It is what makes the
    zero-repo case work: someone who only *runs* jobs on existing clusters never needs
    a checkout, a config repo, or a directory to be standing in.
    """
    override = os.environ.get("CLIMORC_CONFIG_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base).expanduser().resolve() / "climorc"


def config_search_path() -> tuple[Path, ...]:
    """The roots to search for a user-config file, in order.

    Order: the config root, then the per-user config directory, then the climorc tree
    as a last resort so a single checkout works with no setup.

    ``$CLIMORC_HOME`` collapses this to the named root alone. If the user named a root
    they meant that one, and quietly falling back to another registry would answer a
    misconfiguration with somebody else's clusters instead of an error.
    """
    root = project_root()
    if os.environ.get("CLIMORC_HOME"):
        return (root,)
    candidates = (root, user_config_dir(), tool_root())
    return tuple(dict.fromkeys(candidates))


#: Where an org may drop its own CESM CIME templates, relative to the config root.
ORG_CESM_TEMPLATES = "cesm-configs"


def org_cesm_templates_dir() -> Path | None:
    """An org's own CIME templates, if it ships any.

    Deliberately NOT resolved through :func:`config_search_path`. That function
    collapses to ``$CLIMORC_HOME`` alone and never falls back, which is right for the
    registry -- silently answering a misconfigured root with somebody else's clusters
    would be worse than an error. CESM configs want the opposite: climorc ships a
    working set, and an org overrides them only if it has reason to. So a missing
    directory here is the normal case, not a misconfiguration.

    Returns ``None`` when the org ships none, which leaves the role on the templates
    bundled with climorc.
    """
    candidate = project_root() / ORG_CESM_TEMPLATES
    return candidate if candidate.is_dir() else None


def own_tool(name: str) -> str:
    """Absolute path to an executable that ships with climorc's own dependencies.

    ``pcluster`` and ``ansible-playbook`` are climorc *dependencies*, so they are
    installed beside the interpreter running climorc — not necessarily on ``$PATH``.
    Invoking them by bare name only works from an activated environment, which is
    why it worked under ``uv run`` from the checkout and nowhere else. Resolving
    them against ``sys.executable`` makes them reachable however climorc was
    started, and independent of the user's current directory.

    ``$PATH`` is still consulted as a fallback, so a deliberately-installed copy
    elsewhere keeps working. Tools climorc does *not* own — terraform, gcloud,
    aws, packer, gcluster — are legitimately found on ``$PATH`` and must not use
    this.
    """
    candidate = Path(sys.executable).parent / (f"{name}.exe" if os.name == "nt" else name)
    if candidate.is_file():
        return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise ClimorcError(
        f"{name} is not installed alongside climorc (looked in {candidate.parent} and on PATH). "
        f"It ships as a climorc dependency — reinstall climorc, or run `uv sync` in a source checkout."
    )
