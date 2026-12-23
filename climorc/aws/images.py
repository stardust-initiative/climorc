"""AWS image management commands: build, copy, list."""

import subprocess

import typer

from climorc.aws import AWS_DEFAULT_PROFILE, AWS_DEFAULT_REGION
from climorc.aws.auth import check_aws_authentication
from climorc.aws.invoke_aws_cli import list_cesm_amis, newest_cesm_ami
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


def _aws_text(cmd: list[str], env: dict[str, str]) -> str:
    """One AWS CLI call's text output (``run`` streams instead of capturing)."""
    try:
        out = subprocess.run([*cmd, "--output", "text"], env=env, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"{' '.join(cmd[:3])} failed: {e.stderr.strip() or e}") from e
    return out.stdout.strip()


@app.command("copy")
def aws_image_copy(
    to_region: str = typer.Option(..., "--to-region", help="Region a new cluster is in"),
    image: str = typer.Option("", "--image", help="AMI to copy (default: the newest CESM AMI in --region)"),
    region: str = typer.Option(AWS_DEFAULT_REGION, help="Region the AMI is in"),
    profile: str = typer.Option(AWS_DEFAULT_PROFILE, help="AWS profile to use"),
) -> None:
    """Copy a CESM AMI to another region, and wait until it is available there.

    AMIs are regional. `climorc clusters add` writes the newest CESM AMI of the zone's
    region into the entry, so copy before adding a cluster in a new region.
    """
    check_aws_authentication(profile)
    env = make_aws_env(profile, region)
    source = image or newest_cesm_ami(region, env)
    if not source:
        console.print(f"[red]No CESM AMI in {region}. Build one: climorc aws image build --region {region}[/red]")
        raise typer.Exit(1)
    try:
        name = _aws_text(
            ["aws", "ec2", "describe-images", "--image-ids", source, "--region", region, "--query", "Images[0].Name"],
            env,
        )
        copied = _aws_text(
            [
                "aws",
                "ec2",
                "copy-image",
                "--source-region",
                region,
                "--source-image-id",
                source,
                "--name",
                name,
                "--description",
                f"Copy of {source} from {region}",
                "--copy-image-tags",
                "--region",
                to_region,
                "--query",
                "ImageId",
            ],
            env,
        )
        console.print(f"[blue]Copying {source} ({name}) to {to_region} as {copied}; waiting until available...[/blue]")
        # `wait image-available` gives up after 10 min; a copy can take longer.
        for _ in range(6):
            if (
                run(
                    ["aws", "ec2", "wait", "image-available", "--image-ids", copied, "--region", to_region],
                    env=env,
                    check=False,
                ).returncode
                == 0
            ):
                break
        else:
            console.print(
                f"[yellow]{copied} is not available yet; check: climorc aws image list --region {to_region}[/yellow]"
            )
            raise typer.Exit(1)
    except ClimorcError as e:
        console.print(f"[red]Image copy failed: {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]{copied} is available in {to_region}. `climorc clusters add` there will use it.[/green]")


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
