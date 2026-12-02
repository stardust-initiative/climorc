"""AWS image management commands: build, list."""

import typer

from climorc.aws import AWS_DEFAULT_PROFILE, AWS_DEFAULT_REGION
from climorc.aws.auth import check_aws_authentication
from climorc.aws.invoke_aws_cli import list_cesm_amis
from climorc.aws.query import make_aws_env
from climorc.exceptions import ClimorcError
from climorc.utils.console import console
from climorc.utils.paths import tool_root
from climorc.utils.run import climorc_env, run

app = typer.Typer(help="Image management commands (AWS)")

#: Packer bakery for the AWS CESM AMI.
_BAKERY = "aws/bakery/cesm-hpc"


@app.command("build")
def aws_image_build(
    region: str = typer.Option(AWS_DEFAULT_REGION, help="AWS region to build in"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Build the AWS CESM AMI with Packer."""
    check_aws_authentication(profile)
    bakery = tool_root() / _BAKERY
    # Packer reads AWS_PROFILE from the env (no --profile flag); drop it when unset.
    env = climorc_env({"AWS_PROFILE": profile or None})
    console.print(f"[blue]Building AWS CESM AMI in '{region}'...[/blue]")
    try:
        run(["packer", "init", "cesm-slurm.pkr.hcl"], cwd=bakery, env=env)
        run(["packer", "build", "-var", f"aws_region={region}", "cesm-slurm.pkr.hcl"], cwd=bakery, env=env)
    except ClimorcError as e:
        console.print(f"[red]Image build failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("list")
def aws_list_cesm_images(
    region: str = typer.Option(AWS_DEFAULT_REGION, help="AWS region"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """List available CESM AMIs in the AWS account."""
    check_aws_authentication(profile)

    console.print(f"[blue]Listing CESM AMIs in region '{region}'...[/blue]")

    try:
        env = make_aws_env(profile, region)

        output = list_cesm_amis(region, env)
        if output.strip():
            console.print(output)
        else:
            console.print("[yellow]No CESM AMIs found.[/yellow]")

    except ClimorcError as e:
        console.print(f"[red]Error listing AMIs: {e}[/red]")
        raise typer.Exit(1)
