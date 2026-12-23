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


def registry_deploy_key_names() -> list[str]:
    """Every deploy-key secret the AWS clusters in clusters.yaml read (their cesm_mods)."""
    from climorc.config import settings
    from climorc.registry import cesm_mods_secret_names

    names: list[str] = []
    for cfg in settings.aws.cluster_configs.values():
        names += cesm_mods_secret_names(cfg.get("cesm_mods"))
    return list(dict.fromkeys(names))


@app.command("replicate")
def aws_deploy_key_replicate(
    to_region: str = typer.Option(..., "--to-region", help="Region a new cluster is in"),
    names: list[str] = typer.Option(None, "--name", "-n", help="Secret (repeatable; default: every cesm_mods key)"),
    region: str = typer.Option(AWS_DEFAULT_REGION, help="Region the secrets live in"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Replicate deploy keys to another region, where a cluster's head node reads them.

    Secrets Manager is regional. A replica follows its primary on every update, and
    the key itself never passes through climorc.
    """
    check_aws_authentication(profile)
    names = names or registry_deploy_key_names()
    if not names:
        console.print("[yellow]clusters.yaml names no deploy-key secrets (cesm_mods); nothing to replicate.[/yellow]")
        return
    profile_args = ["--profile", profile] if profile else []
    failed = False
    for name in names:
        try:
            run(
                [
                    "aws",
                    "secretsmanager",
                    "replicate-secret-to-regions",
                    "--secret-id",
                    name,
                    "--add-replica-regions",
                    f"Region={to_region}",
                    "--region",
                    region,
                    *profile_args,
                ],
            )
            console.print(f"[green]'{name}' replicated to {to_region}.[/green]")
        except ClimorcError as e:
            failed = True
            console.print(f"[red]Replicating '{name}' failed: {e}[/red]")
    if failed:
        raise typer.Exit(1)
