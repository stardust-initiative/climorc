"""GCP deploy-key management: store a GitHub deploy key in Secret Manager."""

from pathlib import Path

import typer

from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.gcp.auth import check_gcp_authentication, get_gcp_project_id
from climorc.utils.console import console
from climorc.utils.run import run

app = typer.Typer(help="GitHub deploy-key management (GCP Secret Manager)")

# Module-level singleton (B008: no typer.Option call in the arg default).
_KEY_FILE_OPTION = typer.Option(..., "--file", "-f", exists=True, dir_okay=False, help="Private deploy-key file")


@app.command("create")
def gcp_deploy_key_create(
    file: Path = _KEY_FILE_OPTION,
    name: str = typer.Option("cesm-github-deploy-key", "--name", "-n", help="Secret name"),
) -> None:
    """Store (or update) a deploy key in GCP Secret Manager."""
    check_gcp_authentication()
    project = settings.gcp.project or get_gcp_project_id()
    try:
        # Create the secret if it doesn't exist yet (ignore "already exists"), then
        # add the key as a new version.
        run(["gcloud", "secrets", "create", name, f"--project={project}"], check=False)
        run(["gcloud", "secrets", "versions", "add", name, f"--data-file={file}", f"--project={project}"])
    except ClimorcError as e:
        console.print(f"[red]Storing deploy key failed: {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Deploy key stored as '{name}'.[/green]")
