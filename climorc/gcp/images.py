"""GCP image management commands: build, promote, list.

A build lands in ``<family>-test``, which dev clusters boot. Prod clusters boot
``<family>``, and their instance templates follow it: every node they create boots its
newest image. So an image reaches prod only through ``promote``, once a dev cluster
has run it.
"""

import typer

from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.gcp.auth import check_gcp_authentication, get_gcp_project_id
from climorc.gcp.invoke_gcp_cli import (
    gcp_copy_image_to_family,
    gcp_list_images,
    gcp_list_slurm_base_images,
    gcp_newest_image,
)
from climorc.registry import gcp_test_family
from climorc.utils.console import console
from climorc.utils.paths import tool_root
from climorc.utils.run import run

app = typer.Typer(help="Image management commands (GCP)")

#: Packer bakery for the GCP Slurm cluster image.
_BAKERY = "gcp/bakery/cesm-hpc"


@app.command("build")
def gcp_image_build(
    zone: str = typer.Option(settings.gcp.default_zone or ..., "--zone", "-z", help="Zone to build in"),
    family: str = typer.Option(
        gcp_test_family(settings.gcp.image_family),
        "--family",
        "-f",
        help="Image family to publish to (default: the test family dev clusters boot; prod gets it through promote)",
    ),
    service_account: str | None = typer.Option(None, "--service-account", help="Builder service account email"),
    network: str | None = typer.Option(None, "--network", help="Builder VPC"),
    subnetwork: str | None = typer.Option(None, "--subnetwork", help="Builder regional subnet"),
    image_name_prefix: str | None = typer.Option(
        None, "--image-name-prefix", help="Image name prefix (default: the Packer template's)"
    ),
    no_observability: bool = typer.Option(False, "--no-observability", help="Omit the observability agent"),
) -> None:
    """Build the GCP Slurm cluster image with Packer, into the configured image family."""
    check_gcp_authentication()
    project = get_gcp_project_id()
    bakery = tool_root() / _BAKERY
    build = [
        "packer",
        "build",
        "-var",
        f"project_id={project}",
        "-var",
        f"zone={zone}",
        "-var",
        f"image_family={family}",
    ]
    for name, value in (
        ("builder_service_account_email", service_account),
        ("network", network),
        ("subnetwork", subnetwork),
        ("image_name_prefix", image_name_prefix),
    ):
        if value:
            build += ["-var", f"{name}={value}"]
    if no_observability:
        build += ["-var", "enable_observability=false"]
    build.append("cesm-slurm.pkr.hcl")
    console.print(f"[blue]Building GCP cluster image family '{family}' in '{zone}' (project '{project}')...[/blue]")
    try:
        run(["packer", "init", "cesm-slurm.pkr.hcl"], cwd=bakery)
        run(build, cwd=bakery)
    except ClimorcError as e:
        console.print(f"[red]Image build failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("promote")
def gcp_image_promote(
    image: str | None = typer.Argument(None, help="Image to promote (default: the newest in the test family)"),
    family: str = typer.Option(settings.gcp.image_family, "--family", "-f", help="The prod family to promote into"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation"),
) -> None:
    """Copy a tested image into the prod family, which prod clusters' new nodes boot."""
    check_gcp_authentication()
    project = get_gcp_project_id()
    test_family = gcp_test_family(family)
    source = image or gcp_newest_image(project, test_family)
    if not source:
        console.print(f"[red]No READY image in '{test_family}'. Build one: climorc gcp image build[/red]")
        raise typer.Exit(1)
    name = f"{source}-promoted"
    console.print(
        f"Promote [bold]{source}[/bold] into [bold]{family}[/bold] as {name}. Every prod cluster that boots "
        f"'{family}' gives it to its next new node."
    )
    if not yes and not typer.confirm("Promote?", default=False):
        raise typer.Exit(1)
    try:
        gcp_copy_image_to_family(project, source, name, family)
    except ClimorcError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]{name} is now the newest image in '{family}'.[/green]")


@app.command("list")
def gcp_images_list(
    family: str = typer.Option(settings.gcp.image_family, "--family", "-f", help="Image family to list"),
    limit: int = typer.Option(10, "--limit", "-l", help="Maximum number of images to show"),
) -> None:
    """List available CESM images for GCP Cluster Toolkit."""
    check_gcp_authentication()
    project_id = get_gcp_project_id()

    console.print(f"[blue]Listing CESM images in project '{project_id}'...[/blue]")

    try:
        output = gcp_list_images(project_id, family, limit)

        if output.strip():
            console.print(f"\n[bold]Images in family '{family}':[/bold]")
            # soft_wrap: gcloud already laid out a fixed-width table; letting rich
            # re-wrap it split DISK_SIZE_GB and its values onto their own lines.
            console.print(output, soft_wrap=True)
        else:
            console.print(f"\n[dim]No images found in family '{family}'[/dim]")

        console.print("\n[bold]Available Slurm HPC base images:[/bold]")
        base_output, base_error = gcp_list_slurm_base_images()
        if base_output.strip():
            console.print(base_output, soft_wrap=True)
        else:
            # Say why. Most often this is a missing compute.images.list permission
            # on the public SchedMD project, which gcloud reports as a warning with
            # a zero exit — indistinguishable from "no images" unless we look.
            console.print("  [dim]Could not list Slurm base images.[/dim]")
            if base_error:
                console.print(f"  [dim]{base_error.splitlines()[-1].strip()}[/dim]")

    except ClimorcError as e:
        console.print(f"[red]Error listing images: {e}[/red]")
        raise typer.Exit(1)
