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


# --- per-cloud init ----------------------------------------------------------- #
#
# `climorc gcp init` / `climorc aws init`: the cloud-wide settings every cluster of
# that cloud shares (prefix, project or profile), written into clusters.yaml, then a
# read-only check of what a first deploy needs. Nothing in the cloud is created: each
# missing piece is reported with the command that creates it.


def _ensure_root(root: Path) -> None:
    """Create the config root's files that do not exist yet, never touching one that does."""
    root.mkdir(parents=True, exist_ok=True)
    for name, body in ((".env", env_body()), (".env.local", ENV_LOCAL), ("clusters.yaml", CLUSTERS_HEADER)):
        path = root / name
        if not path.exists():
            path.write_text(body)
            if name == ".env.local":
                os.chmod(path, 0o600)
            console.print(f"  [green]wrote[/green]   {path}")


def _ok(cmd: list[str], env: dict | None = None) -> bool:
    """Whether a read-only probe succeeds. Exit status only: nothing it prints is kept."""
    import subprocess

    try:
        return subprocess.run(cmd, capture_output=True, check=False, env=env).returncode == 0
    except FileNotFoundError:
        return False


def _check(label: str, ok: bool, fix: str) -> bool:
    if ok:
        console.print(f"  [green]✓[/green] {label}")
    else:
        console.print(f"  [red]✗[/red] {label}\n      [dim]{fix}[/dim]")
    return ok


def _write_cloud_settings(cloud: str, prefix: str, values: dict) -> Path:
    from climorc.clusters import registry_path
    from climorc.utils import yamledit

    path = registry_path()
    _ensure_root(path.parent)
    with yamledit.edit(path) as doc:
        if prefix:
            doc["prefix"] = prefix
        elif not doc.get("prefix"):
            raise typer.BadParameter("no prefix yet: pass --prefix (your org's short name; buckets are <prefix>-*)")
        # A registry with no clusters yet starts on zonal names; one that has clusters
        # keeps its scheme (`climorc clusters pin-names` moves it).
        if "naming" not in doc and not any(((doc.get(c) or {}).get("clusters") or {}) for c in ("gcp", "aws")):
            from climorc.discovery import set_naming

            set_naming(doc, "zonal")
        section = yamledit.section(doc, cloud)
        for key, value in values.items():
            if value:
                section[key] = value
    console.print(f"[green]{cloud} settings written to {path}[/green]")
    return path


def _current(cloud: str, key: str) -> str:
    """A value already in clusters.yaml: top-level ``prefix``, else ``<cloud>.<key>``."""
    import yaml

    from climorc.clusters import registry_path

    path = registry_path()
    doc = (yaml.safe_load(path.read_text()) or {}) if path.is_file() else {}
    value = doc.get("prefix") if key == "prefix" else (doc.get(cloud) or {}).get(key)
    return str(value or "")


def gcp_init(
    prefix: str = typer.Option("", "--prefix", help="Your org's short name; buckets are named <prefix>-*"),
    project: str = typer.Option("", "--project", help="GCP project (default: the current one, or gcloud's)"),
) -> None:
    """Set up climorc for GCP: prefix and project in clusters.yaml, then check what a deploy needs.

    \b
      climorc gcp init --prefix acme --project acme-hpc
      climorc clusters zones us-central1                    # then: pick a zone
    """
    import subprocess

    if not project:
        project = _current("gcp", "project")
    if not project:
        result = subprocess.run(["gcloud", "config", "get-value", "project"], capture_output=True, text=True)
        project = result.stdout.strip() if result.returncode == 0 else ""
    if not project:
        raise typer.BadParameter("no GCP project: pass --project")
    _write_cloud_settings("gcp", prefix, {"project": project})
    prefix = prefix or _current("gcp", "prefix")

    console.print("\n[bold]Checks[/bold]")
    authed = _check(
        f"gcloud can reach project {project}",
        _ok(["gcloud", "projects", "describe", project, "--format=value(projectId)"]),
        "climorc gcp login",
    )
    if authed:
        _check(
            f"Terraform state bucket gs://{prefix}-tfstate",
            _ok(["gcloud", "storage", "buckets", "describe", f"gs://{prefix}-tfstate", f"--project={project}"]),
            f"gcloud storage buckets create gs://{prefix}-tfstate --project={project} --location=<region> "
            "--uniform-bucket-level-access",
        )
    console.print("\nNext: climorc clusters zones <region>, then climorc clusters add --zone <zone> --write")


def _region_has_what_a_cluster_needs(region: str, env: dict, where: str) -> None:
    """AMIs and secrets are regional: a cluster in a new region needs its own copies."""
    from climorc.aws.deploy_key import registry_deploy_key_names
    from climorc.aws.invoke_aws_cli import newest_cesm_ami

    try:
        ami = newest_cesm_ami(region, env)
    except Exception:  # noqa: BLE001 -- unreadable counts as missing; the hint says what to run
        ami = ""
    _check(
        f"CESM AMI in {region}" + (f" ({ami})" if ami else ""),
        bool(ami),
        f"climorc aws image copy --to-region {region}{where}"
        f"   (or build one there: climorc aws image build --region {region})",
    )
    for name in registry_deploy_key_names():
        _check(
            f"Deploy key '{name}' in {region}",
            _ok(["aws", "secretsmanager", "describe-secret", "--secret-id", name, "--region", region], env),
            f"climorc aws deploy-key replicate --to-region {region}{where}",
        )


def aws_init(
    prefix: str = typer.Option("", "--prefix", help="Your org's short name; buckets are named <prefix>-*"),
    profile: str = typer.Option("", "--profile", help="AWS profile (default: the current one, or $AWS_PROFILE)"),
    region: str = typer.Option("", "--region", help="Region to check the ParallelCluster API stack in"),
) -> None:
    """Set up climorc for AWS: prefix and profile in clusters.yaml, then check what a deploy needs.

    \b
      climorc aws init --prefix acme --profile acme --region eu-north-1
      climorc clusters zones eu-north-1                      # then: pick a zone
    """
    from climorc.aws.query import make_aws_env

    profile = profile or _current("aws", "profile") or os.environ.get("AWS_PROFILE", "")
    _write_cloud_settings("aws", prefix, {"profile": profile})
    prefix = prefix or _current("aws", "prefix")
    env = make_aws_env(profile, region or os.environ.get("AWS_REGION", ""))
    where = f" --profile {profile}" if profile else ""

    console.print("\n[bold]Checks[/bold]")
    authed = _check(
        f"AWS credentials ({profile or 'default chain'})",
        _ok(["aws", "sts", "get-caller-identity"], env),
        f"climorc aws login{where}",
    )
    if not authed:
        return
    _check(
        f"Terraform state bucket s3://{prefix}-tfstate",
        _ok(["aws", "s3api", "head-bucket", "--bucket", f"{prefix}-tfstate"], env),
        f"aws s3api create-bucket --bucket {prefix}-tfstate --create-bucket-configuration "
        f"LocationConstraint=<region>{where}",
    )
    if region:
        _check(
            f"ParallelCluster API stack in {region}",
            _ok(
                ["aws", "cloudformation", "describe-stacks", "--stack-name", "ParallelClusterApi", "--region", region],
                env,
            ),
            # The root exists once clusters.yaml has a cluster in the region, so the
            # hint comes after `clusters add`; the stack is first needed at deploy.
            f"once a cluster in {region} is in clusters.yaml: climorc tf apply aws-pcluster-api-{region} "
            "(one stack per region, shared by its clusters)",
        )
        _region_has_what_a_cluster_needs(region, env, where)
    else:
        console.print("  [dim]-[/dim] ParallelCluster API stack: pass --region to check it")
    console.print(
        f"\nNext: climorc clusters zones {region or '<region>'}, then climorc clusters add --zone <zone> --write"
    )
