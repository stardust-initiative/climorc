"""Subprocess runner for admin commands (cluster lifecycle, image builds, uploads).

These commands shell out to long-running external tools — terraform, gcluster
(via deploy.sh), packer, ansible-playbook — and stream their output live. The
process environment is composed from settings so those tools resolve the SAME
org identity the CLI does: Ansible's group_vars read ``lookup('env', 'CLIMORC_*')``,
and this module exports ``CLIMORC_PREFIX`` / ``AWS_PROFILE`` etc. for them.
"""

import functools
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import climorc.config
from climorc.exceptions import ClimorcError
from climorc.registry import cesm_mods_aliases_str
from climorc.utils.console import console
from climorc.utils.paths import tool_root
from climorc.workspace import plugin_cache_dir


def climorc_env(extra: dict[str, str | None] | None = None) -> dict[str, str]:
    """Environment for an admin subprocess.

    The current ``os.environ``, plus the settings-derived ``CLIMORC_*`` vars (so
    Ansible/gcluster/packer see the same prefix/profile the CLI resolved), plus
    any per-call ``extra`` vars. ``None``-valued extras are dropped, so callers
    can pass optional values (e.g. an unset profile) without branching.
    """
    # Reference the singleton live via the module (not a captured binding) so a
    # test that reloads climorc.config still sees the current settings instance.
    settings = climorc.config.settings
    env = dict(os.environ)
    # prefix is the shared CLIMORC_PREFIX (identical across aws/gcp settings).
    env["CLIMORC_PREFIX"] = settings.aws.prefix
    # Terraform reads TF_VAR_* only, so bridge the same prefix across. Every root
    # declaring `variable "prefix"` then composes its {prefix}-* names without the
    # org name being restated in each terraform.tfvars. Terraform ignores TF_VAR_*
    # for variables a root does not declare, so this is safe everywhere.
    env["TF_VAR_prefix"] = settings.aws.prefix
    # The AWS root uploads scripts that ship with climorc. A rendered deployment root
    # does not sit at a fixed depth below them (an in-repo one does), so the location is
    # handed over explicitly; roots that do not declare the variable ignore it.
    env["TF_VAR_repo_shared_scripts_dir"] = str(tool_root() / "shared" / "scripts")
    # One provider download per machine instead of one per root. Every rendered root
    # (and every gcluster group under it) otherwise pulls its own copy of the same
    # providers into its .terraform/ -- hundreds of MB each, most of a workspace's
    # size. It sits inside the workspace so $CLIMORC_WORKSPACE moves it too and
    # deleting the workspace still resets everything. An operator's own setting wins.
    if not env.get("TF_PLUGIN_CACHE_DIR"):
        env["TF_PLUGIN_CACHE_DIR"] = str(plugin_cache_dir())
    # An inventory source Ansible cannot parse (a missing plugin or library) is only a
    # warning by default, and the play then runs against no hosts. Make it fatal.
    env.setdefault("ANSIBLE_INVENTORY_UNPARSED_FAILED", "True")
    if settings.aws.default_profile:
        env["CLIMORC_AWS_DEFAULT_PROFILE"] = settings.aws.default_profile
    # GCP project for every child: the Ansible dynamic inventory and the IAP-tunnel
    # ProxyCommand (CLIMORC_GCP_PROJECT), plus gcloud, Terraform's google provider,
    # gcluster and google-auth (see gcp_project_env). No default: an unset project
    # yields an empty inventory (fails safely) rather than targeting someone else's
    # project. A cluster command passes its own project as `extra`, which wins below.
    if settings.gcp.project:
        env.update(gcp_project_env(settings.gcp.project))
    # The CESM mods defaults (CLIMORC_CESM_MODS_*) are per cluster, so they are not
    # set here: `cluster configure` passes cesm_mods_env(cfg) as `extra`.
    for key, value in (extra or {}).items():
        if value is not None:
            env[key] = value
    return env


def gcp_project_env(project: str) -> dict[str, str]:
    """Env vars that point every GCP tool a child process runs at ``project``.

    gcloud reads ``CLOUDSDK_CORE_PROJECT``; Terraform's google provider and most client
    libraries read ``GOOGLE_CLOUD_PROJECT``; google-auth bills user-credential API calls
    to ``GOOGLE_CLOUD_QUOTA_PROJECT``; climorc's own Ansible inventory and SSH proxy read
    ``CLIMORC_GCP_PROJECT``. Without them, children fell back to the operator's gcloud
    defaults: an unrelated active project, and ADC with no quota project, so google-auth
    warned on every call.

    They are set per child process and never written to gcloud's config, so the
    operator's own gcloud settings are untouched. Two climorc commands for two
    projects can run at the same time without affecting each other.
    """
    return {
        "CLIMORC_GCP_PROJECT": project,
        "CLOUDSDK_CORE_PROJECT": project,
        "GOOGLE_CLOUD_PROJECT": project,
        "GOOGLE_CLOUD_QUOTA_PROJECT": project,
    }


#: The env vars the cesm-common role reads (lookup('env', ...)), by cesm_mods key.
CESM_MODS_ENV = {
    "gh_org": "CLIMORC_CESM_MODS_GH_ORG",
    "repo": "CLIMORC_CESM_MODS_REPO",
    "secret": "CLIMORC_CESM_MODS_SECRET",
    "ref": "CLIMORC_CESM_MODS_REF",
    "aliases": "CLIMORC_CESM_MODS_ALIASES",
}


def _alias_set(value: str) -> set[str]:
    """CESM_MODS_ALIASES entries, order- and separator-insensitive."""
    return {e for e in re.split(r"[\s,]+", value or "") if e}


def cesm_mods_env(cfg: dict) -> dict[str, str]:
    """The ``CLIMORC_CESM_MODS_*`` vars ``cluster configure`` hands Ansible for ``cfg``.

    ``cesm-common`` writes them into the cluster's /etc/profile.d/cesm-mods.sh. The
    source is the cluster's resolved ``cesm_mods`` from clusters.yaml (top level merged
    with the cluster's own block). Every var is always set -- empty when unset -- so a
    stray value in the operator's shell can never leak onto a cluster the registry
    configures differently.

    A cluster whose registry declares no ``cesm_mods`` falls back to the deprecated
    ``CLIMORC_CESM_MODS_*`` settings (.env / environment), with a warning.
    """
    legacy = climorc.config.settings.cesm
    legacy_env = {
        CESM_MODS_ENV["gh_org"]: legacy.mods_gh_org,
        CESM_MODS_ENV["repo"]: legacy.mods_repo,
        CESM_MODS_ENV["secret"]: legacy.mods_secret,
        # No legacy setting: `ref` exists only in clusters.yaml.
        CESM_MODS_ENV["ref"]: "",
        CESM_MODS_ENV["aliases"]: legacy.mods_aliases,
    }
    legacy_set = [k for k, v in legacy_env.items() if v]
    mods = cfg.get("cesm_mods")
    if mods is None:
        if legacy_set:
            console.print(
                f"[yellow]Deprecated:[/yellow] cesm mods settings come from {', '.join(legacy_set)} "
                "(.env/environment); move them to `cesm_mods:` in clusters.yaml (see docs/cesm-mods.md).",
                soft_wrap=True,
            )
        return legacy_env

    env = {var: mods.get(key, "") for key, var in CESM_MODS_ENV.items() if key != "aliases"}
    env[CESM_MODS_ENV["aliases"]] = cesm_mods_aliases_str(mods.get("aliases") or {})

    def _same(var: str) -> bool:
        if var == CESM_MODS_ENV["aliases"]:
            return _alias_set(legacy_env[var]) == _alias_set(env[var])
        return legacy_env[var] == env[var]

    ignored = [var for var in legacy_set if not _same(var)]
    if ignored:
        console.print(
            f"[yellow]Warning:[/yellow] {', '.join(ignored)} (.env/environment) ignored for "
            f"'{cfg.get('alias', '?')}': clusters.yaml `cesm_mods` wins.",
            soft_wrap=True,
        )
    return env


@functools.cache
def _systemd_inhibit_works() -> bool:
    """Whether this session may take a sleep inhibitor lock.

    No logind (containers, WSL1) or no polkit grant for this session (some SSH and
    headless sessions) makes ``systemd-inhibit`` exit non-zero. Wrapping a command in it
    would then fail the command itself, so probe once with a no-op first.
    """
    try:
        r = subprocess.run(
            ["systemd-inhibit", "--what=sleep:idle", "--who=climorc", "--why=probe", "--mode=block", "true"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def _inhibitor(why: str) -> list[str]:
    """A prefix that keeps the machine awake while the wrapped command runs.

    deploy, configure, destroy and image builds run for 10-60 min. If the laptop
    suspends meanwhile, the remote side keeps going but the local terraform,
    gcluster or Ansible process is frozen. On wake it fails part-way, with cloud
    resources half-created or half-destroyed (2026-12 e2e: a destroy "hung" for 100
    min because the laptop slept 6 s after it started). Lid-close sleep is not
    covered: logind and macOS ignore these locks for the lid by default.

    ``CLIMORC_NO_INHIBIT=1`` turns it off.
    """
    if os.environ.get("CLIMORC_NO_INHIBIT"):
        return []
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        # -i: no idle sleep; -s: no system sleep on AC power. Lasts as long as the command.
        return ["caffeinate", "-i", "-s"]
    if sys.platform.startswith("linux") and shutil.which("systemd-inhibit") and _systemd_inhibit_works():
        return ["systemd-inhibit", "--what=sleep:idle", "--who=climorc", f"--why={why}", "--mode=block"]
    return []


def run(
    cmd: list[str],
    *,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """Run ``cmd``, streaming stdout/stderr to the terminal.

    Raises :class:`ClimorcError` on a non-zero exit when ``check`` is True. ``env``
    defaults to :func:`climorc_env` so the org identity is always injected. The
    command runs under a sleep inhibitor where one is available (:func:`_inhibitor`).
    """
    console.print(f"[dim]$ {shlex.join(cmd)}[/dim]")
    result = subprocess.run(
        _inhibitor(f"climorc: {Path(cmd[0]).name}") + cmd,
        cwd=str(cwd) if cwd is not None else None,
        env=env if env is not None else climorc_env(),
    )
    if check and result.returncode != 0:
        raise ClimorcError(f"Command failed (exit {result.returncode}): {shlex.join(cmd)}")
    return result
