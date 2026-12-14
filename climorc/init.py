"""`climorc init`: create a config root, so nobody has to assemble one by hand.

A config root is a directory holding ``.env``, ``clusters.yaml`` and (optionally)
``bucket-sync.yaml`` -- see :func:`climorc.utils.paths.project_root`. With no argument it
is the per-user ``~/.config/climorc``, which climorc finds from any directory: one
person, no repository. ``--repo`` lays the same files out as a team's config repository
instead: it adds a ``pyproject.toml`` that pins this climorc version, so everyone who
runs ``uv sync`` in it gets the same tool, and a ``.gitignore`` that keeps secrets and
Terraform state out of git.

Existing files are never overwritten without ``--force``: a config root is the one
thing climorc cannot regenerate.
"""

import os
import sys
from pathlib import Path

import typer

from climorc import __version__
from climorc.utils.console import console
from climorc.utils.paths import tool_root, user_config_dir

REPO_URL = "https://github.com/stardust-initiative/climorc"

ENV_LOCAL = """\
# Secrets for climorc: API keys and anything else that must not be committed.
# Same variables as .env; values here win. Keep this file out of git (mode 600).
# e.g. CLIMORC_OBSERVE_CLICKHOUSE_API_KEY_SECRET=...
"""

CLUSTERS_HEADER = """\
# Your clusters. Nothing is defined yet; add one of:
#
#   climorc clusters discover --save                    # import clusters that are running
#   climorc gcp partitions list -z <zone>               # what a zone offers
#   climorc clusters add <alias> --zone <zone> --write   # compose an entry from it
#
# `climorc clusters show <alias>` prints everything derived from an entry. Every
# option is shown in climorc's clusters.yaml.example; the full schema is in
# docs/CONFIGURATION.md.
"""

GITIGNORE = """\
# Secrets: .env is shared, .env.local is not.
.env.local
# uv
.venv/
# Terraform, for roots you apply by hand
.terraform/
.terraform.lock.hcl
*.tfstate
*.tfstate.backup
"""


def pyproject(name: str) -> str:
    return f"""\
# Pins the climorc this configuration is tested with. `uv sync` installs it into
# .venv; run it with `uv run climorc ...`. To upgrade, change the tag, run `uv lock`,
# and check `climorc clusters render <alias>` for every cluster before deploying.
[project]
name = "{name}"
version = "0"
requires-python = ">=3.12"
dependencies = ["climorc"]

[tool.uv]
package = false

[tool.uv.sources]
climorc = {{ git = "{REPO_URL}", tag = "v{__version__}" }}
"""


def env_body() -> str:
    """``.env.example`` as shipped: every knob documented, all commented out.

    Prefix and project go in clusters.yaml (see :func:`clusters_body`), which climorc
    reads them from too -- one place for each value, and .env stays a pure override.
    """
    example = tool_root() / ".env.example"
    return example.read_text() if example.is_file() else "# See climorc's .env.example for every setting.\n"


def clusters_body(prefix: str, gcp_project: str) -> str:
    lines = [CLUSTERS_HEADER]
    if prefix:
        lines.append(f"prefix: {prefix}\n")
    if gcp_project:
        lines.append(f"gcp:\n  project: {gcp_project}\n")
    return "\n".join(lines)


def _ask(value: str | None, question: str) -> str:
    if value is not None:
        return value
    if sys.stdin.isatty():
        return typer.prompt(question, default="", show_default=False).strip()
    return ""


def init(
    directory: Path | None = typer.Argument(
        None, help="Where to create the config root. Default: ~/.config/climorc (or $CLIMORC_CONFIG_DIR)."
    ),
    prefix: str | None = typer.Option(None, "--prefix", help="Your org's short name; buckets are named {prefix}-*."),
    gcp_project: str | None = typer.Option(None, "--gcp-project", help="The GCP project your clusters live in."),
    repo: bool = typer.Option(False, "--repo", help="Also write pyproject.toml (pins climorc) and .gitignore."),
    force: bool = typer.Option(False, "--force", help="Overwrite files that already exist."),
) -> None:
    """Create a config root: .env, .env.local and clusters.yaml (and, with --repo, a pinned pyproject.toml).

    \b
      climorc init                              # ~/.config/climorc, found from anywhere
      climorc init ./acme-climorc --repo        # a config repository for a team
    """
    root = (directory or user_config_dir()).expanduser().resolve()
    prefix = _ask(prefix, "Org prefix (bucket names become <prefix>-*; blank to set later)")
    gcp_project = _ask(gcp_project, "GCP project (blank if you don't use GCP)")

    files: dict[str, str] = {
        ".env": env_body(),
        ".env.local": ENV_LOCAL,
        "clusters.yaml": clusters_body(prefix, gcp_project),
    }
    if repo:
        files["pyproject.toml"] = pyproject(root.name)
        files[".gitignore"] = GITIGNORE

    root.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        path = root / name
        if path.exists() and not force:
            console.print(f"  [yellow]kept[/yellow]    {path} (exists; --force to overwrite)")
            continue
        path.write_text(body)
        if name == ".env.local":
            os.chmod(path, 0o600)
        console.print(f"  [green]wrote[/green]   {path}")

    console.print(f"\n[bold]Config root:[/bold] {root}")
    found_anywhere = root == user_config_dir().resolve()
    if repo:
        console.print(f"Next: cd {root} && git init && uv sync, then run climorc as `uv run climorc ...` there.")
    elif not found_anywhere:
        console.print(f"climorc finds it when you run from inside {root}, or anywhere with CLIMORC_HOME={root}.")
    if not prefix:
        console.print("Set `prefix:` in clusters.yaml (or CLIMORC_PREFIX in .env) before deploying anything.")
    console.print(
        "Then add a cluster (`climorc clusters discover --save` or `climorc clusters add`) and run `climorc doctor`."
    )
