"""AWS authentication commands and helpers."""

import os
import subprocess
import sys

import typer

from climorc.aws import AWS_DEFAULT_PROFILE
from climorc.utils.console import console

app = typer.Typer()


def _profile_env(profile: str) -> dict[str, str]:
    """Return an env dict that selects ``profile`` (or the default credential chain).

    An empty ``profile`` uses the AWS default credential chain (env vars, then the
    SSO token cache, then the EC2 instance role) instead of a named profile — how
    climorc authenticates on an analysis workstation, which carries an IAM role
    rather than copied credentials.
    """
    env = os.environ.copy()
    if profile:
        env["AWS_PROFILE"] = profile
    else:
        env.pop("AWS_PROFILE", None)
    return env


@app.command()
def login(
    profile: str = typer.Option(
        AWS_DEFAULT_PROFILE,
        "--profile",
        help="AWS profile to log in (empty = default credential chain).",
    ),
    force: bool = typer.Option(False, "--force", "-f", help="Re-run `aws sso login` even if already authenticated."),
) -> None:
    """Authenticate with AWS via IAM Identity Center (SSO)."""
    aws_login(profile, force=force)


def aws_identity(profile: str = "") -> str | None:
    """The caller's ARN when credentials already work, else ``None``."""
    try:
        result = subprocess.run(
            ["aws", "sts", "get-caller-identity", "--query", "Arn", "--output", "text"],
            capture_output=True,
            text=True,
            check=False,
            env=_profile_env(profile),
        )
    except FileNotFoundError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def aws_login(profile: str = "", force: bool = False) -> None:
    """Ensure AWS credentials are usable, running ``aws sso login`` if they are not.

    SSO is only one way to hold valid AWS credentials — static keys, env vars and
    an instance role are all equally valid, and none of them can be "logged in"
    to. So check first and treat working credentials as success; going straight to
    ``aws sso login`` made this command fail on a perfectly good non-SSO profile
    ("Missing the following required SSO configuration values"). ``--force``
    re-runs the SSO flow anyway, e.g. to refresh a session before it expires.

    The SSO path itself requires a one-time profile in ``~/.aws/config``
    (``aws configure sso``); unlike ``gcloud auth login`` there is no fully
    self-bootstrapping browser flow.
    """
    if not force:
        arn = aws_identity(profile)
        if arn:
            where = f"profile '{profile}'" if profile else "the default credential chain"
            console.print(f"[green]✓ Already authenticated via {where} as {arn}[/green]")
            console.print("[dim]Nothing to do. Use --force to re-run `aws sso login` anyway.[/dim]")
            return

    console.print("[blue]Starting AWS IAM Identity Center (SSO) authentication...[/blue]")

    cmd = ["aws", "sso", "login"]
    if profile:
        cmd += ["--profile", profile]

    try:
        subprocess.run(cmd, check=True)
        console.print("[green]✓ Successfully authenticated with AWS![/green]")
    except subprocess.CalledProcessError:
        console.print("[red]Error: AWS SSO authentication failed.[/red]")
        console.print(
            "[yellow]If you have not configured SSO yet, run 'aws configure sso' first "
            "(or set --profile/AWS_PROFILE, or use static keys via 'aws configure').[/yellow]"
        )
        raise typer.Exit(1)
    except FileNotFoundError:
        console.print("[red]Error: AWS CLI not found. Please install AWS CLI first.[/red]")
        raise typer.Exit(1)


def _offer_login_or_exit(profile: str, message: str) -> None:
    """Prompt for interactive SSO login when attached to a TTY, else exit with guidance.

    On a workstation climorc runs headless (e.g. driven by a Claude agent) and
    authenticates via the attached IAM role, so there is no one to answer a prompt —
    fail fast with actionable guidance instead of blocking on input.
    """
    console.print(f"[yellow]{message}[/yellow]")
    if sys.stdin.isatty() and typer.confirm("Would you like to login now?"):
        aws_login(profile)
        return
    if profile:
        console.print(
            f"[red]AWS authentication required. Run 'climorc aws login --profile {profile}' "
            f"(or 'aws configure --profile {profile}').[/red]"
        )
    else:
        console.print(
            "[red]AWS authentication required. Run 'climorc aws login', set --profile/AWS_PROFILE, "
            "or on a workstation ensure the analysis-workstation IAM role is attached.[/red]"
        )
    raise typer.Exit(1)


def check_aws_authentication(profile: str = "") -> None:
    """Check that AWS credentials are usable.

    An empty ``profile`` uses the default credential chain (env vars, then the SSO
    token cache, then the EC2 instance role) instead of a named profile.
    """
    try:
        result = subprocess.run(
            ["aws", "sts", "get-caller-identity"],
            capture_output=True,
            text=True,
            check=False,
            env=_profile_env(profile),
        )

        if result.returncode != 0:
            if profile:
                _offer_login_or_exit(profile, f"AWS authentication failed for profile '{profile}'.")
            else:
                _offer_login_or_exit(profile, "AWS authentication failed for the default credential chain.")

    except FileNotFoundError:
        console.print("[yellow]AWS CLI not found.[/yellow]")
        console.print("[red]Please install AWS CLI first.[/red]")
        raise typer.Exit(1)
