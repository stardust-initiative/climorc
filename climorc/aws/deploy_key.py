"""AWS deploy-key management: store a GitHub deploy key in Secrets Manager."""

from pathlib import Path

import typer

from climorc.aws import AWS_DEFAULT_PROFILE, AWS_DEFAULT_REGION
from climorc.aws.auth import check_aws_authentication
from climorc.exceptions import ClimorcError
from climorc.utils.console import console
from climorc.utils.run import run

app = typer.Typer(help="GitHub deploy-key management (AWS Secrets Manager)")

# Module-level singleton (B008: no typer.Option call in the arg default).
_KEY_FILE_OPTION = typer.Option(..., "--file", "-f", exists=True, dir_okay=False, help="Private deploy-key file")


@app.command("create")
def aws_deploy_key_create(
    file: Path = _KEY_FILE_OPTION,
    name: str = typer.Option("cesm-github-deploy-key", "--name", "-n", help="Secret name"),
    region: str = typer.Option(AWS_DEFAULT_REGION, help="AWS region"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Store (or update) a deploy key in AWS Secrets Manager."""
    check_aws_authentication(profile)
    profile_args = ["--profile", profile] if profile else []
    secret_string = f"file://{file}"
    try:
        created = run(
            [
                "aws",
                "secretsmanager",
                "create-secret",
                "--name",
                name,
                "--secret-string",
                secret_string,
                "--region",
                region,
                *profile_args,
            ],
            check=False,
        )
        if created.returncode != 0:
            console.print(f"[yellow]Secret '{name}' exists — storing a new version...[/yellow]")
            run(
                [
                    "aws",
                    "secretsmanager",
                    "put-secret-value",
                    "--secret-id",
                    name,
                    "--secret-string",
                    secret_string,
                    "--region",
                    region,
                    *profile_args,
                ],
            )
    except ClimorcError as e:
        console.print(f"[red]Storing deploy key failed: {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Deploy key stored as '{name}'.[/green]")
