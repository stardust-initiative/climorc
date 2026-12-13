"""`climorc doctor` — local-environment preflight (check + optional --fix install).

Read-only by default: probe each prerequisite for presence + version, verify cloud
auth, check config presence, and print ✅/⚠️/❌ with an OS/arch-specific install
hint. `--fix` turns the hints into action — it shows the install plan, asks once,
runs it (sudo prompts inline), and re-checks.

Supported platforms: Linux, macOS (Intel + Apple Silicon), and Windows **via WSL2**.
Native Windows is unsupported (no bash, Ansible can't be a control node, gcluster
has no Windows build) — doctor hard-fails there and points at WSL2.

Tool version floors come from a single source: `[tool.climorc.min_tool_versions]`
in `pyproject.toml` (the same table `deploy.sh` reads for gcluster).
"""

import contextlib
import importlib.metadata
import io
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import typer

from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.utils.console import console
from climorc.utils.paths import config_search_path, own_tool, tool_root


# --------------------------------------------------------------------------- #
# Platform + version helpers
# --------------------------------------------------------------------------- #
def detect_platform() -> tuple[str, str, bool]:
    """Return ``(os, arch, is_wsl)`` — os ∈ {linux, macos, windows}, arch ∈ {arm64, x86_64}."""
    os_name = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}.get(platform.system(), "linux")
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
    is_wsl = False
    if os_name == "linux":
        try:
            is_wsl = "microsoft" in Path("/proc/version").read_text().lower()
        except OSError:
            is_wsl = bool(os.environ.get("WSL_DISTRO_NAME"))
    return os_name, arch, is_wsl


def min_versions() -> dict[str, str]:
    """`[tool.climorc.min_tool_versions]` from pyproject — the single source of floors."""
    data = tomllib.loads((tool_root() / "pyproject.toml").read_text())
    return data.get("tool", {}).get("climorc", {}).get("min_tool_versions", {})


def tested_versions() -> dict[str, str]:
    """`[tool.climorc.tested_tool_versions]` — the version upstream tests against.

    Distinct from the floor: a tool can satisfy our minimum and still be a version
    its consumer warns about (gcluster does this for Terraform). Reported as a
    note, never a failure.
    """
    data = tomllib.loads((tool_root() / "pyproject.toml").read_text())
    return data.get("tool", {}).get("climorc", {}).get("tested_tool_versions", {})


def _parse_ver(s: str) -> tuple[int, int, int]:
    nums = [int(n) for n in re.findall(r"\d+", s)[:3]]
    nums += [0] * (3 - len(nums))
    return tuple(nums)  # type: ignore[return-value]


def ver_ge(have: str, floor: str) -> bool:
    """Is version `have` >= `floor` (numeric, padded to 3 components)?"""
    return _parse_ver(have) >= _parse_ver(floor)


def tool_version(cmd: list[str], pattern: str = r"\d+\.\d+(?:\.\d+)?") -> str | None:
    """First version-looking token from `cmd`'s output, or None if absent/unrunnable."""
    if shutil.which(cmd[0]) is None:
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(pattern, (out.stdout or "") + (out.stderr or ""))
    return m.group(0) if m else None


def pkg_version(dist: str) -> str | None:
    """Installed version of a Python distribution (venv dep), or None."""
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return None


# --------------------------------------------------------------------------- #
# Result model
# --------------------------------------------------------------------------- #
@dataclass
class Result:
    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str
    hint: str = ""
    install: list[str] = field(default_factory=list)  # shell commands for --fix


_ICON = {"ok": "✅", "warn": "⚠️", "fail": "❌"}


# --------------------------------------------------------------------------- #
# Install commands (per tool, per OS; arch-substituted)
# --------------------------------------------------------------------------- #
# Deliberately explicit static commands (reviewable in one place). `--fix` runs
# each via the shell with inherited stdio. Sudo-free wherever possible (direct
# user-space installs into ~/.local/bin, nvm, uv) — only the SSM plugin (deb/pkg
# only) and AWS CLI on macOS (.pkg) still need sudo. Tools installed to
# ~/.local/bin / nvm / gcloud's home dir may need a new shell (or ~/.local/bin on
# PATH) before they're visible.
def _hashicorp_binary(tool: str, hc_os: str, hc_arch: str, floor: str) -> list[str]:
    """Sudo-free: resolve the latest release (checkpoint API, fall back to the
    floor) and drop the single binary into ~/.local/bin."""
    check = "curl -fsSL https://checkpoint-api.hashicorp.com/v1/check/" + tool
    parse = 'grep -oE \'"current_version":"[^"]+"\' | cut -d\'"\' -f4'
    return [
        'mkdir -p "$HOME/.local/bin"',
        "ver=$(" + check + " | " + parse + "); ver=${ver:-" + floor + "}; "
        "curl -fsSLo /tmp/"
        + tool
        + '.zip "https://releases.hashicorp.com/'
        + tool
        + "/${ver}/"
        + tool
        + "_${ver}_"
        + hc_os
        + "_"
        + hc_arch
        + '.zip"',
        "unzip -o /tmp/" + tool + '.zip -d "$HOME/.local/bin"',
    ]


def install_cmds(tool: str, os_name: str, arch: str) -> list[str]:
    mv = min_versions()
    ssm_mac = "mac_arm64" if arch == "arm64" else "mac"
    ssm_deb = "ubuntu_arm64" if arch == "arm64" else "ubuntu_64bit"
    aws_zip = "awscli-exe-linux-aarch64.zip" if arch == "arm64" else "awscli-exe-linux-x86_64.zip"
    hc_arch = "arm64" if arch == "arm64" else "amd64"
    hc_os = "darwin" if os_name == "macos" else "linux"  # HashiCorp releases use "darwin"
    gc_os = "mac" if os_name == "macos" else "linux"  # gcluster bundles use "mac"
    table: dict[str, dict[str, list[str]]] = {
        "uv": {"*": ["curl -LsSf https://astral.sh/uv/install.sh | sh"]},
        "python": {"*": ["uv python install 3.12"]},
        # Sudo-free direct binary → ~/.local/bin (same model as gcluster).
        "terraform": {"*": _hashicorp_binary("terraform", hc_os, hc_arch, mv.get("terraform", "1.12.2"))},
        "packer": {"*": _hashicorp_binary("packer", hc_os, hc_arch, mv.get("packer", "1.15.3"))},
        "aws": {
            # macOS .pkg needs sudo (no clean user-space path); Linux installs to ~/.local (no sudo).
            "macos": [
                'curl "https://awscli.amazonaws.com/AWSCLIV2.pkg" -o /tmp/AWSCLIV2.pkg',
                "sudo installer -pkg /tmp/AWSCLIV2.pkg -target /",
            ],
            "linux": [
                f'curl -fsSLo /tmp/awscliv2.zip "https://awscli.amazonaws.com/{aws_zip}"',
                'unzip -q -o /tmp/awscliv2.zip -d /tmp && /tmp/aws/install --install-dir "$HOME/.local/aws-cli" --bin-dir "$HOME/.local/bin" --update',
            ],
        },
        # SSM plugin ships only as deb/rpm/pkg → system install → sudo unavoidable.
        "session-manager-plugin": {
            "macos": [
                f'curl "https://s3.amazonaws.com/session-manager-downloads/plugin/latest/{ssm_mac}/session-manager-plugin.pkg" -o /tmp/sm-plugin.pkg',
                "sudo installer -pkg /tmp/sm-plugin.pkg -target /",
                "sudo ln -sf /usr/local/sessionmanagerplugin/bin/session-manager-plugin /usr/local/bin/session-manager-plugin",
            ],
            "linux": [
                f'curl "https://s3.amazonaws.com/session-manager-downloads/plugin/latest/{ssm_deb}/session-manager-plugin.deb" -o /tmp/sm-plugin.deb',
                "sudo dpkg -i /tmp/sm-plugin.deb",
            ],
        },
        # macOS: brew (no sudo). Linux: nvm (user-space; needs a new shell to load).
        "node": {
            "macos": ["brew install node"],
            "linux": [
                "curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash",
                'export NVM_DIR="$HOME/.nvm" && [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" && nvm install --lts',
            ],
        },
        # macOS: brew cask (no sudo). Linux: the home-dir installer (no sudo; adds to shell rc).
        "gcloud": {
            "macos": ["brew install --cask gcloud-cli"],
            "linux": ['curl -fsSL https://sdk.cloud.google.com | bash -s -- --disable-prompts --install-dir="$HOME"'],
        },
        # Prebuilt bundle (no Go build): fetch the latest release's os/arch bundle → ~/.local/bin.
        # NB: gcluster uses the "mac" OS token (not HashiCorp's "darwin"); arch is amd64/arm64.
        # Use the version-less releases/latest/download redirect (github.com, not
        # api.github.com) — the API path is unauthenticated-rate-limited (60/hr per IP)
        # and 403s on shared CI/NAT egress; the redirect is not rate-limited.
        "gcluster": {
            "*": [
                'mkdir -p "$HOME/.local/bin"',
                f'curl -fsSL "https://github.com/GoogleCloudPlatform/cluster-toolkit/releases/latest/download/gcluster_bundle_{gc_os}_{hc_arch}.zip" -o /tmp/gcluster.zip',
                'unzip -q -o /tmp/gcluster.zip -d /tmp/gcluster && cp /tmp/gcluster/gcluster "$HOME/.local/bin/gcluster" && chmod +x "$HOME/.local/bin/gcluster"',
            ],
        },
        # Python deps — installed by uv into the project venv (no sudo).
        "pcluster": {"*": ["uv sync"]},
        # ansible-core is a climorc dependency; missing means a broken climorc install.
        "ansible": {"*": ["uv sync"]},
    }
    per_tool = table.get(tool, {})
    return per_tool.get(os_name) or per_tool.get("*") or []


def _hint(tool: str, os_name: str, arch: str) -> str:
    cmds = install_cmds(tool, os_name, arch)
    return " && ".join(cmds) if cmds else f"install {tool} (see the Prerequisites section of README.md)"


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
# group ∈ {"shared", "aws", "gcp"}; severity ∈ {"required", "optional"}
@dataclass
class ToolCheck:
    name: str
    group: str
    detect: str  # "cmd:<argv>" resolved below, or "pkg:<dist>", or "python"
    version_cmd: list[str] = field(default_factory=list)
    dist: str = ""
    floor_key: str = ""  # key in min_tool_versions; "" = presence only
    severity: str = "required"
    exe: str = ""  # for "pkg" checks: the executable climorc shells out to


CHECKS: list[ToolCheck] = [
    ToolCheck("python", "shared", "python", floor_key="_python"),
    ToolCheck("uv", "shared", "cmd", version_cmd=["uv", "--version"]),
    ToolCheck("terraform", "shared", "cmd", version_cmd=["terraform", "version"], floor_key="terraform"),
    ToolCheck("packer", "shared", "cmd", version_cmd=["packer", "version"], floor_key="packer"),
    ToolCheck("aws", "aws", "cmd", version_cmd=["aws", "--version"], floor_key="_aws2"),
    ToolCheck("session-manager-plugin", "aws", "cmd", version_cmd=["session-manager-plugin", "--version"]),
    ToolCheck("pcluster", "aws", "pkg", dist="aws-parallelcluster", floor_key="_pcluster", exe="pcluster"),
    ToolCheck("node", "aws", "cmd", version_cmd=["node", "--version"], floor_key="node"),
    ToolCheck("gcloud", "gcp", "cmd", version_cmd=["gcloud", "--version"]),
    ToolCheck("gcluster", "gcp", "cmd", version_cmd=["gcluster", "--version"], floor_key="gcluster"),
    # Both clouds configure their clusters with Ansible.
    ToolCheck("ansible", "shared", "pkg", dist="ansible-core", floor_key="_ansible", exe="ansible-playbook"),
]

# Floors that don't live in the min_tool_versions table (they live in pyproject
# standard fields) — resolved specially.
_SPECIAL_FLOORS = {"_python": "3.12", "_aws2": "2", "_pcluster": "3.14.1", "_ansible": "2.18"}


def _tested_note(name: str, have: str, want_gcp: bool) -> str:
    """`" (gcluster tests on X)"` when the installed version differs from it.

    Only under a GCP scope: terraform is a shared tool, but the warning this note
    explains is emitted by gcluster during a GCP deploy. On `doctor --aws` it
    would be noise about a tool that run does not touch.
    """
    if not want_gcp:
        return ""
    tested = tested_versions().get(name, "")
    if tested and _parse_ver(have) != _parse_ver(tested):
        return f"  (gcluster tests on {tested}; its warning is expected)"
    return ""


def _check_tool(c: ToolCheck, floors: dict[str, str], os_name: str, arch: str, want_gcp: bool = True) -> Result:
    floor = floors.get(c.floor_key) or _SPECIAL_FLOORS.get(c.floor_key, "")
    install = install_cmds(c.name, os_name, arch)
    hint = _hint(c.name, os_name, arch)

    if c.name == "python":
        have = ".".join(str(n) for n in sys.version_info[:3])
        ok = ver_ge(have, floor)
        return Result(
            "python", "ok" if ok else "fail", f"{have}  (>= {floor})", "" if ok else hint, [] if ok else install
        )

    have = pkg_version(c.dist) if c.detect == "pkg" else tool_version(c.version_cmd)
    if have is None:
        sev = "warn" if c.severity == "optional" else "fail"
        detail = "not found"
        if c.detect == "pkg":
            detail = "not found (reinstall climorc, or `uv sync` in a checkout)"
        return Result(c.name, sev, detail, hint, install)

    # A "pkg" check proves the distribution is installed; climorc runs these as
    # subprocesses, so it also has to be able to *find the executable*. Reporting
    # ok on metadata alone certified environments where the command then died with
    # a FileNotFoundError — the one failure a preflight tool must not have.
    if c.detect == "pkg" and c.exe:
        try:
            own_tool(c.exe)
        except ClimorcError:
            sev = "warn" if c.severity == "optional" else "fail"
            return Result(
                c.name,
                sev,
                f"{have} installed, but the `{c.exe}` executable is not reachable",
                hint,
                install,
            )

    # aws CLI: floor is the major version.
    if c.floor_key == "_aws2":
        ok = _parse_ver(have)[0] >= 2
        return Result("aws", "ok" if ok else "fail", f"{have}  (need v2)", "" if ok else hint, [] if ok else install)

    if not floor:
        return Result(c.name, "ok", have)
    if ver_ge(have, floor):
        return Result(c.name, "ok", f"{have}  (>= {floor}){_tested_note(c.name, have, want_gcp)}")
    # Present but too old: a required tool that's below its floor will break
    # downstream (e.g. packer < gcluster's runtime floor), so fail — not warn.
    status = "warn" if c.severity == "optional" else "fail"
    return Result(c.name, status, f"{have}  (>= {floor})", hint, install)


# --------------------------------------------------------------------------- #
# Auth + config checks
# --------------------------------------------------------------------------- #
@contextlib.contextmanager
def _quiet():
    """Swallow a reused helper's own console output so doctor owns the report."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        yield


def _check_collections() -> Result:
    """The Ansible collections the playbooks import (``ansible-core`` ships none)."""
    from climorc.utils import galaxy

    try:
        absent = galaxy.missing()
        install = [shlex.join(galaxy.install_cmd())]
    except ClimorcError as e:  # ansible-galaxy itself missing: the ansible check says why
        return Result("Ansible collections", "fail", str(e))
    if not absent:
        return Result("Ansible collections", "ok", f"{len(galaxy.required())} installed")
    return Result(
        "Ansible collections",
        "fail",
        f"missing {', '.join(absent)} (`cluster configure` installs them, or run the fix)",
        install[0],
        install,
    )


def _check_aws_auth() -> Result:
    from climorc.aws.auth import check_aws_authentication

    profile = settings.aws.default_profile
    try:
        with _quiet():
            check_aws_authentication(profile)
        return Result("AWS auth", "ok", f"profile {profile or '(default chain)'}")
    except Exception:
        return Result("AWS auth", "fail", "not authenticated", f"aws configure --profile {profile or '<name>'}")


def _gcloud_default_project() -> str:
    try:
        r = subprocess.run(["gcloud", "config", "get-value", "project"], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _check_gcp_auth() -> Result:
    from climorc.gcp.auth import check_gcp_authentication, get_gcp_project_id

    try:
        with _quiet():
            check_gcp_authentication()
            proj = get_gcp_project_id()
        detail = f"project {proj}"
        default = _gcloud_default_project()
        if default and default != proj:
            # Not a problem: climorc passes its project to every child. Said so that an
            # operator who sees gcloud's default elsewhere is not left wondering.
            detail += f" (gcloud's own default, {default}, is not used)"
        return Result("GCP auth", "ok", detail)
    except Exception:
        return Result("GCP auth", "fail", "not authenticated", "climorc gcp login")


def _check_gcp_adc() -> Result:
    """Application Default Credentials — a SEPARATE credential from the gcloud login.

    Packer and Terraform authenticate with ADC, not with gcloud CLI credentials, and the
    two expire independently. Checking only the CLI login reported a green environment
    while `gcp image build` died 2.6s in on a provider-level `invalid_rapt` that never
    named ADC (#248). This check is what makes the remediation hint reachable.
    """
    from climorc.gcp.auth import adc_is_valid

    with _quiet():
        ok = adc_is_valid()
    if ok:
        return Result("GCP ADC", "ok", "application-default credentials valid")
    return Result(
        "GCP ADC",
        "fail",
        "application-default credentials missing or expired (Packer/Terraform use these)",
        "gcloud auth application-default login",
    )


def _check_state_bucket() -> Result:
    """The ADC identity can read the Terraform state bucket.

    A valid ADC is not enough: if the browser login picked another Google account, the
    credentials are fresh but cannot read state, and every deploy dies in
    ``terraform init`` with a 403 that never says which account was used.
    """
    from climorc.gcp.auth import adc_bucket_access

    bucket = settings.terraform.state_bucket
    with _quiet():
        status = adc_bucket_access(bucket)
    if status == "ok":
        return Result("Terraform state", "ok", f"gs://{bucket} readable with ADC")
    if status == "denied":
        return Result(
            "Terraform state",
            "fail",
            f"ADC identity cannot read gs://{bucket} (logged in with the wrong account?)",
            "gcloud auth application-default login  # as an account with access to the bucket",
        )
    if status == "missing":
        return Result(
            "Terraform state",
            "fail",
            f"gs://{bucket} does not exist",
            "set CLIMORC_TF_STATE_BUCKET, or create the bucket (docs/config-repo.md)",
        )
    return Result("Terraform state", "warn", f"could not check gs://{bucket} (network or API error)")


def _config_file(name: str) -> Path | None:
    """The file climorc actually reads for ``name`` -- the same search the CLI uses."""
    return next((root / name for root in config_search_path() if (root / name).is_file()), None)


def _check_config() -> list[Result]:
    out: list[Result] = []
    env = _config_file(".env")
    out.append(
        Result(".env", "ok", str(env))
        if env
        else Result(".env", "warn", "not found (using built-in defaults)", "climorc init")
    )
    if settings.aws.prefix == "myorg":
        out.append(
            Result(
                "CLIMORC_PREFIX",
                "warn",
                "placeholder 'myorg' — buckets resolve to nonexistent myorg-*",
                "set `prefix:` in clusters.yaml (or CLIMORC_PREFIX in .env)",
            )
        )
    else:
        out.append(Result("CLIMORC_PREFIX", "ok", settings.aws.prefix))
    for reg, needed_for in (("clusters.yaml", "every cluster command"), ("bucket-sync.yaml", "`climorc bucket-sync`")):
        found = _config_file(reg)
        out.append(
            Result(
                reg,
                "ok" if found else "warn",
                str(found) if found else f"not found (needed for {needed_for})",
                "" if found or reg != "clusters.yaml" else "climorc init, then climorc clusters discover --save",
            )
        )
    return out


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def run_checks(want_aws: bool, want_gcp: bool, os_name: str, arch: str) -> dict[str, list[Result]]:
    floors = min_versions()
    tooling: list[Result] = []
    for c in CHECKS:
        if c.group == "aws" and not want_aws:
            continue
        if c.group == "gcp" and not want_gcp:
            continue
        tooling.append(_check_tool(c, floors, os_name, arch, want_gcp))
    tooling.append(_check_collections())
    auth: list[Result] = []
    if want_aws:
        auth.append(_check_aws_auth())
    if want_gcp:
        auth.append(_check_gcp_auth())
        adc = _check_gcp_adc()
        auth.append(adc)
        if adc.status == "ok":
            # Only meaningful with working credentials; a stale ADC is already a fail.
            auth.append(_check_state_bucket())
    return {"Tooling": tooling, "Auth": auth, "Config": _check_config()}


def _render(sections: dict[str, list[Result]], is_wsl: bool) -> None:
    for title, results in sections.items():
        if not results:
            continue
        console.print(f"[bold]{title}[/bold]")
        for r in results:
            line = f"  {_ICON[r.status]} {r.name:<24} {r.detail}"
            console.print(line)
            if r.status != "ok" and r.hint:
                console.print(f"       [dim]fix:[/dim] {r.hint}")
    if is_wsl:
        console.print(
            "\n[dim]WSL detected — if cloud auth fails, check browser-auth "
            "(`gcloud auth login` / `aws sso login` need the Windows browser or "
            "`--no-launch-browser`) and clock skew (`sudo hwclock -s`).[/dim]"
        )


def _problems(sections: dict[str, list[Result]]) -> list[Result]:
    return [r for rs in sections.values() for r in rs if r.status == "fail"]


def _install_plan(sections: dict[str, list[Result]]) -> list[tuple[str, list[str]]]:
    """Ordered (tool, commands) for everything with install commands (fail or warn)."""
    order = [c.name for c in CHECKS]
    plan: list[tuple[str, list[str]]] = []
    for r in sections["Tooling"]:
        if r.install:
            plan.append((r.name, r.install))
    plan.sort(key=lambda p: order.index(p[0]) if p[0] in order else 99)
    return plan


def _run_install(plan: list[tuple[str, list[str]]]) -> None:
    for tool, cmds in plan:
        console.print(f"\n[blue]▶ installing {tool}[/blue]")
        for cmd in cmds:
            console.print(f"[dim]$ {cmd}[/dim]")
            result = subprocess.run(cmd, shell=True)  # noqa: S602 — static, reviewed commands
            if result.returncode != 0:
                console.print(f"[yellow]  {tool}: step failed (exit {result.returncode}); continuing[/yellow]")
                break


def doctor(
    aws: bool = typer.Option(False, "--aws", help="Check AWS tooling/auth only"),
    gcp: bool = typer.Option(False, "--gcp", help="Check GCP tooling/auth only"),
    fix: bool = typer.Option(False, "--fix", help="Install missing prerequisites (shows a plan, then runs it)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the --fix confirmation prompt"),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output"),
) -> None:
    """Check the local environment for everything climorc needs (and optionally install it)."""
    os_name, arch, is_wsl = detect_platform()

    if os_name == "windows" and not is_wsl:
        console.print(
            "[red]climorc is not supported on native Windows.[/red]\n"
            "Install WSL2 (`wsl --install`, choose Ubuntu) and run climorc inside it — "
            "Ansible can't run as a control node on native Windows, and the SSM/IAP + bash "
            "workflow needs a POSIX shell."
        )
        raise typer.Exit(1)

    # Default (no cloud flag) checks both clouds.
    want_aws, want_gcp = (aws, gcp) if (aws or gcp) else (True, True)
    sections = run_checks(want_aws, want_gcp, os_name, arch)

    if json_out:
        payload = {
            "platform": {"os": os_name, "arch": arch, "wsl": is_wsl},
            "checks": {t: [vars(r) for r in rs] for t, rs in sections.items()},
        }
        console.print_json(json.dumps(payload))
        raise typer.Exit(1 if _problems(sections) else 0)

    console.print(f"[dim]platform: {os_name}/{arch}{' (WSL2)' if is_wsl else ''}[/dim]\n")
    _render(sections, is_wsl)

    if fix:
        plan = _install_plan(sections)
        if not plan:
            console.print("\n[green]Nothing to install — all tooling is present.[/green]")
        else:
            console.print("\n[bold]--fix will install:[/bold]")
            for tool, cmds in plan:
                console.print(f"  • {tool}")
                for cmd in cmds:
                    console.print(f"      [dim]{cmd}[/dim]")
            if not yes:
                typer.confirm("\nRun these install steps now?", abort=True)
            _run_install(plan)
            console.print(
                "\n[dim]Note: installs to ~/.local/bin, nvm, or gcloud's home dir may need a new "
                "shell (or ~/.local/bin on PATH) to be seen. If a tool still shows ❌ below, open a "
                "new shell and re-run `climorc doctor`.[/dim]"
            )
            console.print("\n[bold]Re-checking...[/bold]\n")
            sections = run_checks(want_aws, want_gcp, os_name, arch)
            _render(sections, is_wsl)

    problems = _problems(sections)
    if problems:
        console.print(
            f"\n[red]{len(problems)} problem(s).[/red] Fix the ❌ items, then see QUICKSTART.md for account/infra setup."
        )
        raise typer.Exit(1)
    console.print("\n[green]All required checks passed.[/green] Next: QUICKSTART.md for account/infra setup.")
