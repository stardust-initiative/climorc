"""GCP authentication commands and helpers."""

import subprocess
import sys

import typer

from climorc.utils.console import console

app = typer.Typer()


def _offer_login_or_exit(message: str) -> None:
    """Prompt for interactive login when attached to a TTY, else exit with guidance.

    On a workstation climorc runs headless (e.g. driven by a Claude agent) and
    authenticates via the attached service account, so there is no one to answer a
    prompt — fail fast with actionable guidance instead of blocking on input.
    """
    console.print(f"[yellow]{message}[/yellow]")
    if sys.stdin.isatty() and typer.confirm("Would you like to login now?"):
        gcp_login()
        return
    console.print(
        "[red]GCP authentication required. Run 'climorc gcp login', or on a workstation "
        "ensure the analysis-workstation service account is attached.[/red]"
    )
    raise typer.Exit(1)


@app.command()
def login() -> None:
    """Authenticate with Google Cloud using gcloud CLI."""
    gcp_login()


def gcp_login() -> None:
    """Authenticate BOTH credentials gcloud keeps, because climorc needs both.

    ``gcloud auth login`` gets credentials for the gcloud CLI. Packer and Terraform
    do not use those: they use Application Default Credentials, refreshed by
    ``gcloud auth application-default login``. Logging in with only the first leaves
    `climorc gcp image build` and `cluster deploy` failing on an opaque provider-level
    ``invalid_grant`` / ``invalid_rapt`` dump that never mentions ADC (#248).
    """
    steps = (
        (["gcloud", "auth", "login"], "gcloud CLI credentials"),
        (
            ["gcloud", "auth", "application-default", "login"],
            "Application Default Credentials (used by Packer and Terraform)",
        ),
    )
    try:
        for cmd, what in steps:
            console.print(f"[blue]Authenticating: {what}...[/blue]")
            subprocess.run(cmd, check=True)
        console.print("[green]✓ Successfully authenticated with Google Cloud (CLI + ADC)![/green]")
    except subprocess.CalledProcessError:
        console.print("[red]Error: gcloud authentication failed.[/red]")
        raise typer.Exit(1)
    except FileNotFoundError:
        console.print("[red]Error: gcloud CLI not found. Please install Google Cloud SDK first.[/red]")
        raise typer.Exit(1)


def adc_is_valid() -> bool:
    """Whether Application Default Credentials exist and can still mint a token.

    This is the credential Packer and Terraform use, and it expires independently of
    the gcloud CLI login — on orgs with a reauth policy it goes stale on its own.

    The token itself is never captured into a variable that is logged, printed or
    returned: only the exit status is used. Per #242, credential material must not
    reach tool output, chat or logs.
    """
    try:
        result = subprocess.run(
            ["gcloud", "auth", "application-default", "print-access-token"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return False
    return result.returncode == 0


def check_gcp_authentication() -> None:
    """Check that the gcloud CLI login works in the project climorc uses.

    The probe runs with ``--project`` set to that project. Without it, gcloud probed its
    own active project, so with a valid login whose default pointed at an unrelated
    project the check passed even though nothing could reach the clusters. A configured
    project (``CLIMORC_GCP_PROJECT`` / ``gcp.project``) also means gcloud needs no
    default project at all.
    """
    from climorc.config import settings

    try:
        project = settings.gcp.project
        if not project:
            result = subprocess.run(
                ["gcloud", "config", "get-value", "project"], capture_output=True, text=True, check=False
            )
            project = result.stdout.strip() if result.returncode == 0 else ""
            if not project:
                _offer_login_or_exit("No default project set or authentication invalid.")
                return

        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "list",
                "--limit=1",
                "--format=value(name)",
                f"--project={project}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        if result.returncode != 0:
            _offer_login_or_exit("Authentication invalid or expired.")

    except FileNotFoundError:
        console.print("[yellow]gcloud CLI not found.[/yellow]")
        console.print("[red]Please install Google Cloud SDK first.[/red]")
        raise typer.Exit(1)


def adc_bucket_access(bucket: str) -> str:
    """Whether Application Default Credentials can list objects in ``bucket``.

    Returns ``"ok"``, ``"denied"`` (401/403), ``"missing"`` (404) or ``"error"``.
    Terraform reads and writes every root's state through ADC, so valid credentials are
    not enough: they must belong to an identity that can use the state bucket. A browser
    login that picked the wrong Google account produces exactly that case, and it used
    to surface only as a 403 halfway into ``terraform init``.

    Only the HTTP status is used. The credentials and token stay inside google-auth's
    session and are never logged or returned (#242).
    """
    import warnings

    try:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        with warnings.catch_warnings():
            # User credentials without a quota project warn on every call; storage reads
            # do not need one, and the warning would bury doctor's own output.
            warnings.simplefilter("ignore")
            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/devstorage.read_only"])
            resp = AuthorizedSession(creds).get(
                f"https://storage.googleapis.com/storage/v1/b/{bucket}/o",
                params={"maxResults": 1, "fields": "kind"},
                timeout=30,
            )
    except Exception:
        return "error"
    if resp.status_code == 200:
        return "ok"
    if resp.status_code in (401, 403):
        return "denied"
    if resp.status_code == 404:
        return "missing"
    return "error"


def get_gcp_project_id() -> str:
    """The GCP project climorc works in.

    The configured project (``CLIMORC_GCP_PROJECT``, else ``gcp.project`` in
    clusters.yaml) wins; gcloud's active project is only the fallback. Asking gcloud
    first meant an operator whose gcloud default pointed at some unrelated project got
    a confident "no instances" for a cluster that was running.
    """
    from climorc.config import settings

    if settings.gcp.project:
        return settings.gcp.project
    try:
        result = subprocess.run(
            ["gcloud", "config", "get-value", "project"], capture_output=True, text=True, check=True
        )
        project_id = result.stdout.strip()
        if not project_id:
            console.print("[red]Error: No default project set. Run 'gcloud config set project PROJECT_ID' first.[/red]")
            raise typer.Exit(1)
        return project_id
    except subprocess.CalledProcessError:
        console.print("[red]Error: Could not get GCP project ID. Make sure you're authenticated with gcloud.[/red]")
        raise typer.Exit(1)
