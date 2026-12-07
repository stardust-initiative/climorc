"""Terraform roots that are not clusters, rendered into the workspace like clusters are.

A handful of roots sit beside the cluster ones: the bucket-sync transfer jobs, the cost
pipeline, the GCP workstation scaffolding and the one-time AWS account bootstrap. Their
``.tf`` files ship with climorc and their inputs (``terraform.tfvars``, sometimes a
``backend.hcl``) belong to the operator. They used to be applied in place, with
``terraform -chdir=<climorc>/bucket-sync``, which put the operator's inputs and a
``.terraform/`` directory inside climorc's own tree -- for an installed climorc, inside
``site-packages``.

Now each one is rendered on demand into ``<workspace>/roots/<path>``:

* climorc's ``.tf`` files are linked in, and so is every directory a ``source = "../.."``
  reaches. The layout under ``roots/`` mirrors climorc's tree, so those relative sources
  resolve exactly as they do in a checkout.
* The operator's inputs are linked in from ``<config root>/terraform/<name>/``.
* Values climorc already knows are written to ``climorc.auto.tfvars`` (bucket-sync's
  registry path, for one).

A root with a remote backend (all but one) has nothing authoritative in the workspace,
so deleting it costs a re-render, as for clusters. A root with **no** backend keeps its
state on local disk; that state must outlive the cache, so it is pointed at
``$XDG_STATE_HOME/climorc/terraform/<name>/`` instead (see :func:`state_dir`).

Backward compatibility: inputs are still found where they used to be -- beside the
``.tf`` files in a config repo that vendored them, or in climorc's own tree -- with a
warning naming the new location. A local state file left in one of those places is
copied (never moved, never overwritten) to the state directory on first render.
"""

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from climorc.config import bucket_sync_file
from climorc.exceptions import ClimorcError
from climorc.utils.console import console
from climorc.utils.paths import located_root, tool_root
from climorc.workspace import hcl, tfvars_body, workspace_root

#: The directory in a config root that holds each root's inputs, one subdirectory per root.
INPUTS_DIR = "terraform"

#: Files in an inputs directory that are linked into the rendered root.
_INPUT_PATTERNS = ("terraform.tfvars", "terraform.tfvars.json", "*.auto.tfvars", "*.auto.tfvars.json", "backend.hcl")

#: Written by climorc into the rendered root; never an operator's.
_GENERATED = ("climorc.auto.tfvars", "backend.tf")

_SOURCE_RE = re.compile(r'^\s*source\s*=\s*"(\.{1,2}/[^"]+)"', re.MULTILINE)
_BACKEND_RE = re.compile(r'^\s*backend\s+"(\w+)"', re.MULTILINE)


@dataclass(frozen=True)
class Root:
    """A hand-applied Terraform root: its name and where it lives in climorc's tree."""

    name: str
    path: str
    summary: str

    @property
    def source(self) -> Path:
        return tool_root() / self.path

    def tf_files(self) -> list[Path]:
        """The root's own ``.tf`` files (not those of directories below it)."""
        return sorted(p for p in self.source.glob("*.tf") if p.is_file())

    def backend(self) -> str | None:
        """The backend type the root declares, or ``None`` when it keeps local state."""
        for tf in self.tf_files():
            match = _BACKEND_RE.search(tf.read_text())
            if match:
                return match.group(1)
        return None

    def declares(self, variable: str) -> bool:
        pattern = re.compile(rf'^\s*variable\s+"{re.escape(variable)}"', re.MULTILINE)
        return any(pattern.search(tf.read_text()) for tf in self.tf_files())


_FIXED = (
    Root("bucket-sync", "bucket-sync", "cross-cloud Storage Transfer jobs (from bucket-sync.yaml)"),
    Root("gcp-workstations", "gcp/terraform/workstations", "GCP analysis-workstation scaffolding"),
    Root("aws-account", "aws/terraform", "one-time AWS account bootstrap (local state)"),
)


def roots() -> dict[str, Root]:
    """Every hand-applied root, by name.

    Cost deployments are discovered (``<cloud>/cost-monitoring/deployments/<dir>`` becomes
    ``<cloud>-cost-<dir>``), so adding one to climorc needs no change here.
    """
    found = {r.name: r for r in _FIXED}
    for cloud in ("aws", "gcp"):
        base = tool_root() / cloud / "cost-monitoring" / "deployments"
        if not base.is_dir():
            continue
        for dep in sorted(p for p in base.iterdir() if (p / "main.tf").is_file()):
            name = f"{cloud}-cost-{dep.name}"
            found[name] = Root(name, f"{cloud}/cost-monitoring/deployments/{dep.name}", f"{cloud.upper()} cost export")
    return found


def get_root(name: str) -> Root:
    known = roots()
    if name not in known:
        raise ClimorcError(f"no Terraform root named '{name}'. Known: {', '.join(known)}")
    return known[name]


def state_dir() -> Path:
    """Where roots without a remote backend keep their state.

    ``$CLIMORC_STATE_DIR``, else ``$XDG_STATE_HOME/climorc`` (``~/.local/state/climorc``).
    XDG defines this directory for exactly this: data that must persist across runs but
    is not worth putting in a config repo. It is deliberately *not* the cache.
    """
    override = os.environ.get("CLIMORC_STATE_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base).expanduser().resolve() / "climorc"


def state_file(root: Root) -> Path:
    return state_dir() / "terraform" / root.name / "terraform.tfstate"


def inputs_dir(root: Root) -> Path | None:
    """The operator's directory for this root's inputs, if a config root exists."""
    config = located_root()
    return config / INPUTS_DIR / root.name if config else None


def _input_files(directory: Path) -> list[Path]:
    files: dict[str, Path] = {}
    for pattern in _INPUT_PATTERNS:
        for path in directory.glob(pattern):
            if path.is_file():
                files[path.name] = path
    return sorted(files.values())


def _legacy_dirs(root: Root) -> list[Path]:
    """Where inputs lived before ``terraform/<name>/``, newest convention first."""
    candidates = []
    config = located_root()
    if config:
        candidates.append(config / root.path)  # a config repo that vendored the .tf files
    candidates.append(root.source)  # a single climorc checkout
    return list(dict.fromkeys(candidates))


def find_inputs(root: Root) -> tuple[Path | None, list[Path]]:
    """The directory holding this root's inputs and the files to link from it.

    ``terraform/<name>/`` in the config root wins when it exists, even empty: creating it
    is how an operator says "this is where my inputs are now", and an older copy left
    elsewhere must not override it.
    """
    current = inputs_dir(root)
    if current and current.is_dir():
        return current, _input_files(current)
    for legacy in _legacy_dirs(root):
        files = _input_files(legacy)
        if files:
            return legacy, files
    return None, []


def _clear(dest: Path) -> None:
    """Drop what the last render put here, keeping Terraform's own working files."""
    for path in dest.iterdir():
        if path.is_symlink() or path.name in _GENERATED:
            path.unlink()


def _link_sources(root: Root, dest: Path, roots_dir: Path) -> None:
    """Link every directory a relative ``source`` reaches, at its mirrored position."""
    tree = tool_root().resolve()
    for tf in root.tf_files():
        for rel in _SOURCE_RE.findall(tf.read_text()):
            target = (root.source / rel).resolve()
            try:
                mirrored = roots_dir / target.relative_to(tree)
            except ValueError as e:
                raise ClimorcError(f"{tf.name} in '{root.name}' sources {rel}, outside climorc's tree") from e
            if mirrored.is_symlink() or not mirrored.exists():
                mirrored.parent.mkdir(parents=True, exist_ok=True)
                if mirrored.is_symlink():
                    mirrored.unlink()
                mirrored.symlink_to(target)


def _adopt_legacy_state(root: Root, target: Path) -> None:
    """Copy a local state file from where older layouts kept it, once."""
    candidates = [d / "terraform.tfstate" for d in ([inputs_dir(root)] if inputs_dir(root) else [])]
    candidates += [d / "terraform.tfstate" for d in _legacy_dirs(root)]
    found = [p for p in dict.fromkeys(candidates) if p.is_file() and p.stat().st_size > 0]
    if not found:
        return
    if target.exists():
        if any(p.read_bytes() != target.read_bytes() for p in found):
            console.print(
                f"[yellow]'{root.name}' has state at {target} and a different one at "
                f"{', '.join(map(str, found))}. Using {target}; reconcile them by hand.[/yellow]"
            )
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(found[0], target)
    console.print(
        f"[yellow]Copied '{root.name}' state from {found[0]} to {target} (the original is untouched).[/yellow]"
    )


def render_root(name: str) -> Path:
    """Write a hand-applied root into the workspace and return its directory."""
    root = get_root(name)
    if not root.source.is_dir():
        raise ClimorcError(f"climorc ships no '{root.path}' (looked in {root.source})")

    roots_dir = workspace_root() / "roots"
    dest = roots_dir / root.path
    dest.mkdir(parents=True, exist_ok=True)
    _clear(dest)

    for tf in root.tf_files():
        (dest / tf.name).symlink_to(tf)
    _link_sources(root, dest, roots_dir)

    where, files = find_inputs(root)
    for path in files:
        (dest / path.name).symlink_to(path.resolve())
    if where is not None and where != inputs_dir(root):
        new_home = inputs_dir(root) or f"<config root>/{INPUTS_DIR}/{root.name}"
        names = ", ".join(p.name for p in files)
        console.print(
            f"[yellow]'{root.name}' read its inputs from {where}, an older location. "
            f"Move {names} to {new_home}.[/yellow]"
        )

    auto: dict = {}
    if root.declares("bucket_sync_file"):
        registry = bucket_sync_file()
        if registry:
            auto["bucket_sync_file"] = str(registry.resolve())
    if auto:
        (dest / "climorc.auto.tfvars").write_text(
            "# Written by climorc from your configuration. Edits are overwritten.\n" + tfvars_body(auto)
        )

    if root.backend() is None:
        target = state_file(root)
        _adopt_legacy_state(root, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        (dest / "backend.tf").write_text(
            "# Written by climorc: this root has no remote backend, so its state is kept\n"
            "# outside the (disposable) workspace. Edits are overwritten.\n"
            'terraform {\n  backend "local" {\n'
            f"    path = {hcl(str(target))}\n"
            "  }\n}\n"
        )
    return dest
